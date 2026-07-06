"""
Agent Composition Service.

Enables creating new agents by composing capabilities from multiple source agents.

Example YAML composition:
    name: "Full-Stack Assistant"
    compose:
      - source: research-agent
        include: [capabilities, tools]
        exclude_tools: [dangerous_tool]
      - source: code-agent
        include: [tools, instructions]
      - source: admin:system-agent  # Cross-ecosystem
        include: [tools]
    persona: "A full-stack assistant..."
    model: claude-sonnet-4-20250514
"""

import logging
from typing import Any, Dict, List, Optional

from slugify import slugify
from sqlalchemy.orm import Session

from modules.models import Agent, Ecosystem

logger = logging.getLogger(__name__)


class CompositionError(Exception):
    """Error during agent composition."""
    pass


class AgentCompositionService:
    """
    Service for composing new agents from multiple sources.

    Supports:
    - Composing tools, capabilities, and instructions from multiple agents
    - Cross-ecosystem composition (with ecosystem:slug syntax)
    - Tool exclusion filtering
    - Preview mode
    - Immediate agent creation
    """

    def __init__(
        self,
        db: Session,
        ecosystem_id: int,
        user_id: Optional[int] = None,
    ):
        """
        Initialize the composition service.

        Args:
            db: SQLAlchemy database session
            ecosystem_id: Default ecosystem ID for agent lookups
            user_id: User ID for audit trail
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.user_id = user_id

    def compose_agent(
        self,
        name: str,
        sources: List[Dict[str, Any]],
        persona: Optional[str] = None,
        instructions: Optional[str] = None,
        model: Optional[str] = None,
        provider: Optional[str] = None,
        create_immediately: bool = False,
    ) -> Dict[str, Any]:
        """
        Compose a new agent from multiple sources.

        Args:
            name: Name for the new agent
            sources: List of composition sources, each with:
                - source: Agent slug (or "ecosystem:slug" for cross-ecosystem)
                - include: List of what to include ["tools", "capabilities", "instructions"]
                - exclude_tools: Optional list of tools to exclude
            persona: Custom persona (overrides composed)
            instructions: Custom instructions (overrides composed)
            model: Model ID for the new agent
            provider: Provider for the new agent
            create_immediately: If True, create agent in DB

        Returns:
            Composed agent configuration (and agent_id if created)
        """
        # Build composed configuration
        composed = self._compose_from_sources(sources)

        # Apply overrides
        if persona:
            composed["persona"] = persona
        if instructions:
            composed["instructions"] = instructions
        if model:
            composed["model"] = model
        if provider:
            composed["provider"] = provider

        # Set name and generate slug
        composed["name"] = name
        composed["slug"] = slugify(name)

        result = {
            "status": "success",
            "composed_config": composed,
        }

        # Create agent if requested
        if create_immediately:
            try:
                agent = self._create_agent(composed)
                result["agent_id"] = agent.id
                result["agent_slug"] = agent.slug
            except Exception as e:
                return {
                    "status": "error",
                    "error": f"Failed to create agent: {e}",
                    "composed_config": composed,
                }

        return result

    def preview_composition(
        self,
        sources: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Preview what a composition would produce.

        Args:
            sources: List of composition sources

        Returns:
            Preview of composed configuration with source summary
        """
        try:
            composed = self._compose_from_sources(sources)

            # Build source summary
            source_summary = {}
            for source in sources:
                source_ref = source.get("source", "")
                agent = self._resolve_agent(source_ref)
                if agent:
                    source_summary[source_ref] = {
                        "name": agent.name,
                        "ecosystem": agent.ecosystem.slug if agent.ecosystem else None,
                        "tools_count": len(agent.tools or []),
                        "capabilities_count": len(agent.capabilities or []),
                        "included": source.get("include", []),
                    }

            return {
                "status": "success",
                "composed_config": composed,
                "source_summary": source_summary,
                "total_tools": len(composed.get("tools", [])),
                "total_capabilities": len(composed.get("capabilities", [])),
            }

        except Exception as e:
            return {
                "status": "error",
                "error": str(e),
            }

    def _compose_from_sources(
        self,
        sources: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Build composed configuration from sources.

        Args:
            sources: List of source specifications

        Returns:
            Composed agent configuration
        """
        composed = {
            "tools": [],
            "capabilities": [],
            "instructions": "",
            "persona": "",
        }

        for source in sources:
            source_ref = source.get("source")
            if not source_ref:
                continue

            include = source.get("include", ["tools", "capabilities"])
            exclude_tools = source.get("exclude_tools", [])

            # Resolve agent
            agent = self._resolve_agent(source_ref)
            if not agent:
                raise CompositionError(f"Source agent not found: {source_ref}")

            # Merge requested fields
            if "tools" in include:
                agent_tools = agent.tools or []
                for tool in agent_tools:
                    if tool not in exclude_tools and tool not in composed["tools"]:
                        composed["tools"].append(tool)

            if "capabilities" in include:
                agent_caps = agent.capabilities or []
                for cap in agent_caps:
                    if cap not in composed["capabilities"]:
                        composed["capabilities"].append(cap)

            if "instructions" in include and agent.instructions:
                if composed["instructions"]:
                    composed["instructions"] += "\n\n---\n\n"
                composed["instructions"] += agent.instructions

            if "persona" in include and agent.persona:
                if composed["persona"]:
                    composed["persona"] += " "
                composed["persona"] += agent.persona

        return composed

    def _resolve_agent(self, source_ref: str) -> Optional[Agent]:
        """
        Resolve an agent reference to an Agent object.

        Args:
            source_ref: Agent reference (slug or ecosystem:slug)

        Returns:
            Agent object or None
        """
        # Check for cross-ecosystem reference
        if ":" in source_ref:
            ecosystem_slug, agent_slug = source_ref.split(":", 1)
            ecosystem = self.db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug
            ).first()
            if not ecosystem:
                return None
            ecosystem_id = ecosystem.id
        else:
            agent_slug = source_ref
            ecosystem_id = self.ecosystem_id

        return self.db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == ecosystem_id,
        ).first()

    def _create_agent(self, config: Dict[str, Any]) -> Agent:
        """
        Create an agent from composed configuration.

        Args:
            config: Composed agent configuration

        Returns:
            Created Agent object
        """
        from modules.services.entity_management import AgentService

        service = AgentService(
            self.db,
            ecosystem_id=self.ecosystem_id,
            user_id=self.user_id,
        )

        result = service.create(
            name=config["name"],
            slug=config.get("slug"),
            persona=config.get("persona"),
            instructions=config.get("instructions"),
            model=config.get("model"),
            provider=config.get("provider"),
            tools=config.get("tools", []),
            capabilities=config.get("capabilities", []),
        )

        if not result.success:
            raise CompositionError(result.error)

        return result.entity


def compose_agent_from_yaml(
    db: Session,
    ecosystem_id: int,
    yaml_spec: Dict[str, Any],
    user_id: Optional[int] = None,
) -> Dict[str, Any]:
    """
    Convenience function to compose an agent from YAML specification.

    Supports the 'compose' keyword in YAML:

        name: "Full-Stack Assistant"
        compose:
          - source: research-agent
            include: [capabilities, tools]
          - source: code-agent
            include: [tools]
        persona: "A full-stack assistant..."

    Args:
        db: Database session
        ecosystem_id: Target ecosystem ID
        yaml_spec: YAML specification with 'compose' key
        user_id: User ID for audit

    Returns:
        Composition result
    """
    if "compose" not in yaml_spec:
        return {
            "status": "error",
            "error": "No 'compose' key in YAML specification",
        }

    service = AgentCompositionService(db, ecosystem_id, user_id)

    return service.compose_agent(
        name=yaml_spec.get("name", "Composed Agent"),
        sources=yaml_spec["compose"],
        persona=yaml_spec.get("persona"),
        instructions=yaml_spec.get("instructions"),
        model=yaml_spec.get("model"),
        provider=yaml_spec.get("provider"),
        create_immediately=yaml_spec.get("create_immediately", False),
    )
