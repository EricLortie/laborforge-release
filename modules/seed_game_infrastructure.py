"""
Seed Game Infrastructure

Seeds game-related infrastructure for ecosystems with game capabilities:
- liminal-game MCP server definition
- Polygone ecosystem game settings
- Game-related job assignments
"""

import logging
from typing import Optional
from sqlalchemy.orm import Session

from modules.models import MCPServerDefinition, Ecosystem
from modules.database import SessionLocal

logger = logging.getLogger(__name__)


def seed_game_infrastructure(db: Session) -> dict:
    """
    Seed game-related infrastructure.

    Returns:
        dict: Seeding results with counts
    """
    results = {
        "mcp_definition_created": False,
        "ecosystems_configured": 0,
        "errors": [],
    }

    try:
        # 1. Ensure liminal-game MCP definition exists
        if seed_liminal_mcp_definition(db):
            results["mcp_definition_created"] = True

        # 2. Configure game-capable ecosystems
        results["ecosystems_configured"] = configure_game_ecosystems(db)

        db.commit()
        logger.info(f"Game infrastructure seeding complete: {results}")

    except Exception as e:
        logger.error(f"Error seeding game infrastructure: {e}")
        results["errors"].append(str(e))
        db.rollback()

    return results


def seed_liminal_mcp_definition(db: Session) -> bool:
    """
    Ensure liminal-game MCP server definition exists.

    This definition is used when registering dynamic MCP instances
    for game sessions.

    Returns:
        bool: True if definition was created, False if already exists
    """
    existing = (
        db.query(MCPServerDefinition)
        .filter(MCPServerDefinition.name == "liminal-game")
        .first()
    )

    if existing:
        logger.debug("liminal-game MCP definition already exists")
        return False

    definition = MCPServerDefinition(
        name="liminal-game",
        display_name="The Liminal Game Platform",
        description="AI-first game platform for autonomous agents. "
        "Provides tactical combat, perception, and action tools.",
        transport_type="http",
        is_internal=False,
        is_official=False,
        scope="ecosystem",  # Each ecosystem gets its own instances
        capability_metadata={
            "mcp_connection": {
                "transport": "http",
                "timeout": 30,
            },
            "tool_categories": [
                "perception",
                "action",
                "session",
                "game-state",
                "combat",
            ],
            "allowed_ecosystems": ["polygone", "admin"],
            "requires_vm": True,
            "vm_template": "liminal-game-server",
        },
        # Common tools provided by Liminal MCP
        default_config={
            "tools": [
                "CreateMatch",
                "JoinMatch",
                "LeaveMatch",
                "StopSimulation",
                "GetMatchStats",
                "GetEntityState",
                "PerformAction",
                "Look",
                "Move",
                "Attack",
                "UseAbility",
                "Chat",
            ],
        },
    )

    db.add(definition)
    db.flush()
    logger.info(f"Created liminal-game MCP definition (id={definition.id})")
    return True


def configure_game_ecosystems(db: Session) -> int:
    """
    Configure ecosystems that support game sessions.

    Currently only 'polygone' ecosystem is configured for games.

    Returns:
        int: Number of ecosystems configured
    """
    configured = 0

    # List of ecosystems that should have game capabilities
    game_ecosystems = ["polygone"]

    for eco_slug in game_ecosystems:
        ecosystem = (
            db.query(Ecosystem)
            .filter(Ecosystem.slug == eco_slug)
            .first()
        )

        if not ecosystem:
            logger.warning(f"Ecosystem '{eco_slug}' not found for game configuration")
            continue

        # Polygone is not a core platform ecosystem in seed (admin/brand/social only) but still
        # receives game session settings here.
        from modules.platform_ecosystem_constants import ecosystem_allows_vm_game_infra

        if not ecosystem_allows_vm_game_infra(ecosystem):
            logger.warning(
                f"Ecosystem '{eco_slug}' is not eligible for game infrastructure seeding, skipping"
            )
            continue

        # Update settings with game configuration
        settings = ecosystem.settings or {}
        if "game_sessions" not in settings:
            settings["game_sessions"] = {
                "enabled": True,
                "auto_cleanup": {
                    "enabled": True,
                    "idle_timeout_minutes": 30,
                    "max_duration_hours": 4,
                },
                "defaults": {
                    "game_mode": "deathmatch",
                    "max_agents": 10,
                    "bots": 5,
                },
                "cost_limits": {
                    "max_session_cost_usd": 5.00,
                    "max_daily_cost_usd": 50.00,
                },
            }
            ecosystem.settings = settings
            configured += 1
            logger.info(f"Configured game settings for ecosystem '{eco_slug}'")

    return configured


def seed_game_sessions_mcp_definition(db: Session) -> bool:
    """
    Ensure game-sessions MCP server definition exists.

    This is the platform MCP server that provides game session management tools.

    Returns:
        bool: True if definition was created, False if already exists
    """
    existing = (
        db.query(MCPServerDefinition)
        .filter(MCPServerDefinition.name == "game-sessions")
        .first()
    )

    if existing:
        logger.debug("game-sessions MCP definition already exists")
        return False

    definition = MCPServerDefinition(
        name="game-sessions",
        display_name="Game Sessions",
        description="Platform MCP server for managing game sessions. "
        "Enables agents to create, join, and manage game matches.",
        transport_type="stdio",
        is_internal=True,
        is_official=True,
        scope="global",  # Available to all platform ecosystems
        capability_metadata={
            "mcp_connection": {
                "transport": "stdio",
            },
            "tool_categories": ["game", "session", "management"],
            "required_ecosystem_feature": "is_platform",
        },
        default_config={
            "tools": [
                "create_game_session",
                "list_game_sessions",
                "get_game_session",
                "join_game_session",
                "leave_game_session",
                "end_game_session",
                "get_game_session_metrics",
                "get_my_game_sessions",
            ],
        },
    )

    db.add(definition)
    db.flush()
    logger.info(f"Created game-sessions MCP definition (id={definition.id})")
    return True


def run_seed():
    """Run seeding as standalone script."""
    db = SessionLocal()
    try:
        # Seed both definitions
        seed_liminal_mcp_definition(db)
        seed_game_sessions_mcp_definition(db)
        configure_game_ecosystems(db)
        db.commit()
        print("Game infrastructure seeding complete")
    finally:
        db.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    run_seed()
