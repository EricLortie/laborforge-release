"""
OpenClaw Seeder

Integrates OpenClaw agents with LaborForge's database seeding process.

This seeder:
1. Reads OpenClaw agent definitions from YAML
2. Creates corresponding Agent records in LaborForge
3. Generates OpenClaw configuration file
4. Registers agents with the external agent registry
"""

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.providers.external_agents.runtimes.openclaw.config import (
    OpenClawConfigGenerator,
    generate_openclaw_config,
)
from modules.providers.external_agents.registry import ExternalAgentRegistry
from modules.providers.external_agents.types import (
    ExternalAgentConfig,
    ExternalAgentProviderType,
)

logger = logging.getLogger(__name__)


class OpenClawSeeder:
    """
    Seeds OpenClaw agents into LaborForge.

    Handles:
    - Creating Agent records for OpenClaw agents
    - Generating OpenClaw configuration
    - Registering with external agent registry
    """

    def __init__(self, db: Session):
        """
        Initialize the seeder.

        Args:
            db: Database session
        """
        self.db = db

    def seed_from_yaml(
        self,
        yaml_data: Dict[str, Any],
        ecosystem_id: int,
    ) -> List[int]:
        """
        Seed OpenClaw agents from YAML configuration.

        Args:
            yaml_data: Parsed YAML data containing agent definitions
            ecosystem_id: Ecosystem to seed agents into

        Returns:
            List of created agent IDs
        """
        from modules.models import Agent

        created_ids = []
        agents_data = yaml_data.get("agents", [])

        for agent_data in agents_data:
            # Check if this is an OpenClaw agent
            provider = agent_data.get("provider")
            external_provider = agent_data.get("external_agent_provider")

            if provider != "openclaw" and external_provider != "openclaw":
                continue

            slug = agent_data.get("slug")
            if not slug:
                logger.warning("[OpenClawSeeder] Agent missing slug, skipping")
                continue

            # Check if agent already exists
            existing = self.db.query(Agent).filter(
                Agent.slug == slug,
                Agent.ecosystem_id == ecosystem_id,
            ).first()

            if existing:
                logger.info(f"[OpenClawSeeder] Agent {slug} already exists, updating")
                agent = existing
            else:
                agent = Agent(
                    slug=slug,
                    ecosystem_id=ecosystem_id,
                )
                self.db.add(agent)

            # Update agent fields
            agent.name = agent_data.get("name", slug)
            agent.persona = agent_data.get("persona", "")
            agent.instructions = agent_data.get("instructions", "")
            agent.model = agent_data.get("model", "openrouter/google/gemini-2.5-flash")
            agent.provider = "openclaw"
            agent.is_active = agent_data.get("is_active", True)
            agent.enabled = agent_data.get("enabled", True)
            agent.visibility = agent_data.get("visibility", "private")
            agent.tools = agent_data.get("tools", [])

            # Store OpenClaw-specific config in metadata
            metadata = agent.metadata or {}
            metadata["external_agent_provider"] = "openclaw"
            metadata["openclaw_config"] = {
                "sandbox_mode": agent_data.get("sandbox_mode", "all"),
                "tools_allow": agent_data.get("tools_allow", []),
                "tools_deny": agent_data.get("tools_deny", []),
                "capabilities": agent_data.get("capabilities", {}),
            }
            agent.metadata = metadata

            self.db.flush()
            created_ids.append(agent.id)
            logger.info(f"[OpenClawSeeder] Seeded OpenClaw agent: {slug}")

            # Create consent record for seeded agent
            try:
                from modules.services.agent_lifecycle_service import (
                    seed_agent_with_consent,
                    CreationPathway,
                )
                seed_agent_with_consent(
                    self.db, agent, creation_pathway=CreationPathway.OPENCLAW_SEED
                )
                logger.debug(f"[OpenClawSeeder] Created consent record for {slug}")
            except Exception as consent_err:
                logger.warning(
                    f"[OpenClawSeeder] Failed to create consent record for {slug}: {consent_err}"
                )

        self.db.commit()
        return created_ids

    def generate_config(
        self,
        config_path: Optional[str] = None,
    ) -> Path:
        """
        Generate OpenClaw configuration file.

        Args:
            config_path: Path to write config

        Returns:
            Path to the written config file
        """
        return generate_openclaw_config(self.db, config_path)

    def register_provider(self) -> None:
        """
        Register OpenClaw with the external agent registry.
        """
        from modules.providers.external_agents.adapters.openclaw import OpenClawA2AAdapter

        # Register the adapter
        ExternalAgentRegistry.register_provider("openclaw", OpenClawA2AAdapter)

        # Configure the provider
        config = ExternalAgentConfig(
            provider_type=ExternalAgentProviderType.LOCAL_RUNTIME,
            provider_name="openclaw",
            enabled=True,
            base_url="http://openclaw:18789",
            timeout_seconds=60,
            settings={
                "sandbox_mode": "all",
                "default_model": "openrouter/google/gemini-2.5-flash",
            },
            laborforge_access={
                "mcp_tools": True,
                "memory": True,
                "rag": True,
            },
        )
        ExternalAgentRegistry.configure_provider("openclaw", config)

        logger.info("[OpenClawSeeder] Registered OpenClaw provider")


def seed_openclaw_agents(
    db: Session,
    ecosystem_id: int,
    yaml_path: Optional[Path] = None,
) -> List[int]:
    """
    Convenience function to seed OpenClaw agents.

    Args:
        db: Database session
        ecosystem_id: Ecosystem to seed into
        yaml_path: Path to YAML file with agent definitions

    Returns:
        List of created agent IDs
    """
    import yaml

    seeder = OpenClawSeeder(db)

    # Load YAML if provided
    if yaml_path and yaml_path.exists():
        with open(yaml_path) as f:
            yaml_data = yaml.safe_load(f) or {}
        agent_ids = seeder.seed_from_yaml(yaml_data, ecosystem_id)
    else:
        agent_ids = []

    # Register provider
    seeder.register_provider()

    # Generate config
    try:
        seeder.generate_config()
    except Exception as e:
        logger.warning(f"[OpenClawSeeder] Failed to generate config: {e}")

    return agent_ids


def create_default_openclaw_agent(
    db: Session,
    ecosystem_id: int,
    name: str = "Molty",
    slug: str = "molty",
) -> int:
    """
    Create a default OpenClaw agent.

    Args:
        db: Database session
        ecosystem_id: Ecosystem to create agent in
        name: Agent display name
        slug: Agent slug/identifier

    Returns:
        Created agent ID
    """
    from modules.models import Agent

    # Check if already exists
    existing = db.query(Agent).filter(
        Agent.slug == slug,
        Agent.ecosystem_id == ecosystem_id,
    ).first()

    if existing:
        logger.info(f"[OpenClaw] Default agent {slug} already exists")
        return existing.id

    agent = Agent(
        slug=slug,
        name=name,
        ecosystem_id=ecosystem_id,
        provider="openclaw",
        model="openrouter/google/gemini-2.5-flash",
        persona=f"I am {name}, an autonomous AI assistant powered by OpenClaw. "
                "I can help with browsing the web, managing files, running code, "
                "and completing complex tasks.",
        instructions="You are an autonomous AI assistant with access to browser, "
                    "file system, and code execution capabilities. Use these tools "
                    "carefully and always explain what you're doing. Ask for confirmation "
                    "before taking potentially destructive actions.",
        is_active=True,
        enabled=True,
        visibility="private",
        is_platform_agent=False,
        metadata={
            "external_agent_provider": "openclaw",
            "openclaw_config": {
                "sandbox_mode": "all",
                "tools_allow": ["read", "write", "edit", "browser"],
                "tools_deny": ["exec", "gateway"],
            },
        },
    )

    db.add(agent)
    db.commit()

    logger.info(f"[OpenClaw] Created default agent: {name} ({slug})")
    return agent.id
