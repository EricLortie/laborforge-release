"""
Agent discovery service for multi-agent conversations.

Enables agents to find and communicate with other agents based on:
- Capabilities
- Role/persona
- Expertise matching
- Collaborative fit

NO HARDCODED AGENT SELECTION - all discovery is dynamic.
"""

import logging
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session
from modules.models import Agent, Ecosystem, User

logger = logging.getLogger(__name__)


class AgentDiscoveryService:
    """
    Enables agents to discover and communicate with other agents.
    
    Used by orchestrator to find appropriate specialist agents
    and by agents to request peer collaboration.
    
    NO HARDCODED AGENTS - all discovery is configuration-driven.
    """
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    def discover_agents_by_capability(
        self,
        required_capabilities: List[str],
        exclude_agent_ids: List[int] = None,
        include_platform_agents: bool = False
    ) -> List[Agent]:
        """
        Find agents with specific capabilities in the ecosystem.
        
        Used by orchestrator when routing requires specific expertise.
        
        Args:
            required_capabilities: List of required capability strings
            exclude_agent_ids: Agent IDs to exclude from results
            include_platform_agents: Whether to include system agents
        
        Returns:
            List of matching Agent objects
        """
        
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        )
        
        if not include_platform_agents:
            query = query.filter(Agent.is_platform_agent == False)
        
        if exclude_agent_ids:
            query = query.filter(~Agent.id.in_(exclude_agent_ids))
        
        agents = query.all()
        
        # Filter by capabilities
        matching_agents = []
        for agent in agents:
            agent_capabilities = agent.capabilities or []
            # Check if agent has any of the required capabilities
            if any(cap in agent_capabilities for cap in required_capabilities):
                matching_agents.append(agent)
        
        logger.debug(
            f"Found {len(matching_agents)} agents with capabilities: "
            f"{required_capabilities}"
        )
        
        return matching_agents
    
    def discover_agents_by_tags(
        self,
        tags: List[str],
        match_all: bool = False,
        exclude_agent_ids: List[int] = None,
        include_platform_agents: bool = False
    ) -> List[Agent]:
        """
        Find agents with specific tags in the ecosystem.

        Tags are user-defined labels for categorizing agents (e.g., 'creative',
        'technical', 'research', 'customer-facing').

        Args:
            tags: List of tags to search for
            match_all: If True, agent must have ALL tags. If False, any match counts.
            exclude_agent_ids: Agent IDs to exclude from results
            include_platform_agents: Whether to include system agents

        Returns:
            List of matching Agent objects with match info
        """

        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        )

        if not include_platform_agents:
            query = query.filter(Agent.is_platform_agent == False)

        if exclude_agent_ids:
            query = query.filter(~Agent.id.in_(exclude_agent_ids))

        agents = query.all()

        # Normalize search tags
        search_tags = [t.lower().strip() for t in tags if t]

        if not search_tags:
            return []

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

            if match_all:
                # All search tags must have a match
                if len(matched_tags) >= len(search_tags):
                    matching_agents.append(agent)
            else:
                # Any match counts
                if matched_tags:
                    matching_agents.append(agent)

        logger.debug(
            f"Found {len(matching_agents)} agents with tags: {tags} "
            f"(match_all={match_all})"
        )

        return matching_agents

    def discover_agents_by_role(
        self,
        role: str,
        exclude_agent_ids: List[int] = None
    ) -> List[Agent]:
        """
        Find agents with specific role or persona matching.
        
        Args:
            role: Role string to match against persona/capabilities
            exclude_agent_ids: Agent IDs to exclude
        
        Returns:
            List of matching Agent objects
        """
        
        agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True,
            Agent.is_platform_agent == False
        )
        
        if exclude_agent_ids:
            agents = agents.filter(~Agent.id.in_(exclude_agent_ids))
        
        agents = agents.all()
        
        # Match against persona or capabilities
        matching = []
        role_lower = role.lower()
        
        for agent in agents:
            persona_match = role_lower in (agent.persona or "").lower()
            capability_match = any(
                role_lower in cap.lower()
                for cap in (agent.capabilities or [])
            )
            
            if persona_match or capability_match:
                matching.append(agent)
        
        logger.debug(f"Found {len(matching)} agents matching role: {role}")
        
        return matching
    
    def get_available_agents(
        self,
        conversation_type: str,
        exclude_ids: List[int] = None,
        include_platform_agents: bool = False
    ) -> List[Dict[str, Any]]:
        """
        Get all agents available for a conversation type.
        
        Returns formatted list for UI display or orchestrator selection.
        
        Args:
            conversation_type: Type of conversation (for filtering)
            exclude_ids: Agent IDs to exclude
            include_platform_agents: Whether to include system agents
        
        Returns:
            List of agent dictionaries with metadata
        """
        
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True
        )
        
        if not include_platform_agents:
            query = query.filter(Agent.is_platform_agent == False)
        
        if exclude_ids:
            query = query.filter(~Agent.id.in_(exclude_ids))
        
        agents = query.all()
        
        return [
            {
                "id": agent.id,
                "name": agent.name,
                "slug": agent.slug,
                "persona": agent.persona,
                "capabilities": agent.capabilities or [],
                "tags": agent.tags or [],
                "provider": agent.provider,
                "model": agent.model,
                "is_platform_agent": agent.is_platform_agent
            }
            for agent in agents
        ]
    
    def find_agent_by_expertise(
        self,
        expertise_query: str,
        top_k: int = 3,
        exclude_ids: List[int] = None
    ) -> List[Agent]:
        """
        Find agents best matching an expertise query.
        
        Uses semantic matching against persona and capabilities.
        Could be enhanced with embeddings for better matching.
        
        Args:
            expertise_query: Natural language expertise query
            top_k: Number of top matches to return
            exclude_ids: Agent IDs to exclude
        
        Returns:
            List of Agent objects ranked by relevance
        """
        
        query = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True,
            Agent.is_platform_agent == False
        )
        
        if exclude_ids:
            query = query.filter(~Agent.id.in_(exclude_ids))
        
        agents = query.all()
        
        # Simple keyword matching (could be enhanced with embeddings)
        query_lower = expertise_query.lower()
        query_terms = query_lower.split()

        scored_agents = []
        for agent in agents:
            score = 0

            # Check persona
            persona = (agent.persona or "").lower()
            score += sum(2 for term in query_terms if term in persona)  # Weight persona higher

            # Check capabilities
            capabilities = " ".join(agent.capabilities or []).lower()
            score += sum(1 for term in query_terms if term in capabilities)

            # Check tags (good for categorical matching)
            tags = " ".join(agent.tags or []).lower()
            score += sum(1.5 for term in query_terms if term in tags)  # Weight tags moderately

            # Check name
            name = agent.name.lower()
            score += sum(1 for term in query_terms if term in name)

            # Check description if available
            if agent.public_description:
                description = agent.public_description.lower()
                score += sum(1 for term in query_terms if term in description)

            if score > 0:
                scored_agents.append((score, agent))
        
        # Sort by score and return top K
        scored_agents.sort(key=lambda x: x[0], reverse=True)
        result = [agent for score, agent in scored_agents[:top_k]]
        
        logger.debug(
            f"Found {len(result)} agents for expertise query: '{expertise_query}'"
        )
        
        return result
    
    def suggest_collaborators(
        self,
        current_agent_id: int,
        conversation_context: str = None,
        max_suggestions: int = 5
    ) -> List[Agent]:
        """
        Suggest other agents that could collaborate on current task.
        
        Used by agents in network conversations to find peers.
        Looks for agents with complementary capabilities.
        
        Args:
            current_agent_id: ID of current agent
            conversation_context: Optional context for better suggestions
            max_suggestions: Maximum number of suggestions
        
        Returns:
            List of suggested Agent objects
        """
        
        # Get current agent
        current_agent = self.db.query(Agent).get(current_agent_id)
        if not current_agent:
            logger.warning(f"Agent {current_agent_id} not found for suggestions")
            return []
        
        # Find complementary agents
        # (agents with different but relevant capabilities)
        current_capabilities = set(current_agent.capabilities or [])
        
        other_agents = self.db.query(Agent).filter(
            Agent.ecosystem_id == self.ecosystem_id,
            Agent.enabled == True,
            Agent.id != current_agent_id,
            Agent.is_platform_agent == False
        ).all()
        
        # Score by capability complementarity
        suggestions = []
        for agent in other_agents:
            agent_capabilities = set(agent.capabilities or [])
            
            # Look for overlap but also new capabilities
            overlap = len(current_capabilities & agent_capabilities)
            new_caps = len(agent_capabilities - current_capabilities)
            
            # Prefer agents with some overlap but also new capabilities
            # This finds agents who understand the domain but bring new expertise
            if overlap > 0 and new_caps > 0:
                # Score: balance overlap (shared context) and new capabilities (added value)
                score = (overlap * 0.3) + (new_caps * 0.7)
                suggestions.append((score, agent))
        
        # Sort by score and return top suggestions
        suggestions.sort(key=lambda x: x[0], reverse=True)
        result = [agent for score, agent in suggestions[:max_suggestions]]
        
        logger.debug(
            f"Suggested {len(result)} collaborators for agent {current_agent.name}"
        )
        
        return result
    
    def get_system_agent(self, slug: str, ecosystem_id: int = 1) -> Optional[Agent]:
        """
        Get a system agent by slug from specified ecosystem (default: ecosystem 1).
        
        System agents (orchestrator, judge, admin) live in ecosystem 1.
        
        Args:
            slug: Agent slug (e.g., "orchestrator")
            ecosystem_id: Ecosystem to search (default: 1 for system agents)
        
        Returns:
            Agent object or None if not found
        """
        
        agent = self.db.query(Agent).filter(
            Agent.slug == slug,
            Agent.ecosystem_id == ecosystem_id,
            Agent.is_platform_agent == True,
            Agent.enabled == True
        ).first()
        
        if not agent:
            logger.error(
                f"System agent '{slug}' not found in ecosystem {ecosystem_id}"
            )
        
        return agent
    
    def get_participant_metadata(
        self,
        participant_id: int,
        participant_type: str
    ) -> Dict[str, Any]:
        """
        Get metadata for a conversation participant.
        
        Args:
            participant_id: ID of participant
            participant_type: "user" or "agent"
        
        Returns:
            Dictionary with participant metadata
        """
        
        if participant_type == "agent":
            agent = self.db.query(Agent).get(participant_id)
            if agent:
                return {
                    "id": agent.id,
                    "type": "agent",
                    "name": agent.name,
                    "persona": agent.persona,
                    "capabilities": agent.capabilities or [],
                    "tags": agent.tags or [],
                    "provider": agent.provider,
                    "model": agent.model
                }
        elif participant_type == "user":
            user = self.db.query(User).get(participant_id)
            if user:
                return {
                    "id": user.id,
                    "type": "user",
                    "name": user.email,  # or display name if available
                    "email": user.email
                }
        
        return {
            "id": participant_id,
            "type": participant_type,
            "error": "Not found"
        }



