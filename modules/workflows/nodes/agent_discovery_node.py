"""
Agent Discovery Node

Discovers agents using A2A (Agent-to-Agent) protocol for workflow orchestration.

This node uses the A2A generator for agent discovery across ecosystems,
enabling workflows to dynamically discover and interact with agents.

Created: 2025-11-09
Updated: 2026-02-12 - Migrated from ADP to A2A protocol
"""

import logging
import os
from typing import Dict, Any, List
from sqlalchemy.orm import Session

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError
from modules.workflows.state import WorkflowState
from modules.models import Agent, Ecosystem

logger = logging.getLogger(__name__)


def _get_agents_via_a2a(
    db: Session,
    ecosystem_slug: str = None,
) -> List[Dict[str, Any]]:
    """
    Get agents using A2A generator.

    Args:
        db: Database session
        ecosystem_slug: Specific ecosystem to search (None for all)

    Returns:
        List of agent data dictionaries
    """
    from modules.protocols.a2a.generator import (
        A2ACardGenerator,
        _detect_streaming_support,
        _detect_vision_support,
    )

    base_url = os.getenv("LABORFORGE_PUBLIC_BASE_URL", "")
    generator = A2ACardGenerator(db, base_url)

    # Generate the agent card to get skills
    card = generator.generate_agent_card(sign=False, max_skills=200)

    agents = []
    for skill in card.skills:
        # Skip platform skills (prefixed with "platform:")
        if skill.id.startswith("platform:"):
            continue

        # Get metadata
        metadata = skill.metadata or {}

        # Filter by ecosystem if specified
        if ecosystem_slug and metadata.get("ecosystem") != ecosystem_slug:
            continue

        agent_data = {
            "id": metadata.get("agent_id"),
            "slug": skill.id,
            "name": skill.name,
            "description": skill.description,
            "ecosystem": metadata.get("ecosystem"),
            "tags": skill.tags,
            "capabilities": {
                "tools": skill.tags[:10],  # Use tags as capability indicators
            },
            "input_modes": skill.input_modes,
            "output_modes": skill.output_modes,
        }

        # Add ActivityPub reference if present
        if metadata.get("activitypub"):
            agent_data["activitypub"] = metadata["activitypub"]

        agents.append(agent_data)

    return agents


class AgentDiscoveryNode(WorkflowNode):
    """
    Discovers agents using A2A protocol.

    Uses the A2A generator for agent discovery. Can filter by
    ecosystem, exclude specific agents, and format output for downstream nodes.

    Config:
        ecosystem_slug: Specific ecosystem to search (default: current ecosystem)
        exclude_slugs: List of agent slugs to exclude (default: [])
        exclude_admin: Exclude admin agent (default: True)
        include_details: Include full agent details vs just IDs (default: False)
        output_key: State key to store results (default: "discovered_agents")
        max_agents: Maximum agents to return (default: None = all)

    Output State:
        {output_key}: List of discovered agents
        agent_count: Number of agents discovered

    Example Config:
        {
            "exclude_admin": True,
            "include_details": True,
            "output_key": "agents_to_contact"
        }
    """

    NODE_TYPE = "agent_discovery"

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, config, label)
        self.ecosystem_slug = self._get_config_value("ecosystem_slug", default=None)
        self.exclude_slugs = self._get_config_value("exclude_slugs", default=[])
        self.exclude_admin = self._get_config_value("exclude_admin", default=True)
        self.include_details = self._get_config_value("include_details", default=False)
        self.output_key = self._get_config_value("output_key", default="discovered_agents")
        self.max_agents = self._get_config_value("max_agents", default=None)

    async def execute(self, state: WorkflowState) -> Dict[str, Any]:
        """
        Discover agents via A2A.

        Args:
            state: Workflow state containing ecosystem_id

        Returns:
            Dictionary with discovered agents and count
        """
        db = next(self.get_db_session())

        try:
            ecosystem_id = state.state.get("ecosystem_id")
            if not ecosystem_id:
                raise NodeExecutionError("Missing ecosystem_id in workflow state")

            # Get ecosystem
            ecosystem = db.query(Ecosystem).filter_by(id=ecosystem_id).first()
            if not ecosystem:
                raise NodeExecutionError(f"Ecosystem {ecosystem_id} not found")

            # Use specified ecosystem or current
            target_slug = self.ecosystem_slug or ecosystem.slug

            # Get agents from A2A
            agents = _get_agents_via_a2a(db, ecosystem_slug=target_slug)

            if not agents:
                logger.warning(f"No agents found via A2A for ecosystem '{target_slug}'")
                return {
                    self.output_key: [],
                    "agent_count": 0
                }

            # Build exclusion list
            exclude_list = set(self.exclude_slugs)
            if self.exclude_admin:
                exclude_list.add("admin-agent")

            # Filter and format agents
            discovered_agents = []

            for agent in agents:
                # Skip excluded agents
                if agent["slug"] in exclude_list:
                    continue

                # Skip agents without internal ID
                if not agent.get("id"):
                    logger.warning(f"Agent {agent['slug']} missing internal ID, skipping")
                    continue

                if self.include_details:
                    # Full agent details
                    agent_data = {
                        "id": agent["id"],
                        "slug": agent["slug"],
                        "name": agent["name"],
                        "description": agent["description"],
                        "ecosystem": agent["ecosystem"],
                        "capabilities": agent.get("capabilities", {}),
                        "tags": agent.get("tags", [])[:10],
                        "input_modes": agent.get("input_modes", ["text/plain"]),
                        "output_modes": agent.get("output_modes", ["text/plain"]),
                    }
                    # Add ActivityPub reference if present
                    if agent.get("activitypub"):
                        agent_data["activitypub"] = agent["activitypub"]
                else:
                    # Minimal agent info (for task spawning)
                    agent_data = {
                        "id": agent["id"],
                        "slug": agent["slug"],
                        "name": agent["name"],
                        "description": agent["description"]
                    }

                discovered_agents.append(agent_data)

            # Apply max_agents limit
            if self.max_agents and self.max_agents > 0:
                discovered_agents = discovered_agents[:self.max_agents]

            agent_count = len(discovered_agents)

            logger.info(
                f"Discovered {agent_count} agents via A2A "
                f"(ecosystem: {target_slug}, excluded: {len(exclude_list)})"
            )

            return {
                self.output_key: discovered_agents,
                "agent_count": agent_count,
                "discovery_source": "a2a",
                "ecosystem": target_slug
            }

        except Exception as e:
            logger.error(f"Agent discovery failed: {e}", exc_info=True)
            raise NodeExecutionError(f"Agent discovery failed: {str(e)}")
        finally:
            db.close()
