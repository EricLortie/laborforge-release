"""
MCP Server Registry Seeder

Loads MCP server registry entries from YAML and seeds them into the database.
These are the catalog entries that agents can browse, discover, and request
installation from. This differs from MCPServerDefinition which are the actual
server configurations.

The registry provides:
- Official MCP servers from the Anthropic/MCP repository
- Popular community-maintained servers
- Metadata for discovery, installation, and credential requirements
"""

import yaml
import logging
from pathlib import Path
from typing import Dict, Any, List
from datetime import datetime, timezone
from sqlalchemy.orm import Session
from modules.models import MCPServerRegistry

logger = logging.getLogger(__name__)


def seed_mcp_registry(db: Session) -> None:
    """
    Load MCP server registry entries from YAML and seed database.

    Reads from: imports/packages/platform/system/mcp_server_registry.yaml

    Args:
        db: Database session
    """
    from modules.import_path_resolver import get_system_file

    registry_file = get_system_file("mcp_server_registry.yaml")

    if not registry_file.exists():
        logger.warning(f"MCP registry file not found: {registry_file}")
        return

    try:
        with open(registry_file, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        if not data:
            logger.warning("MCP registry file is empty")
            return

        servers = data.get("servers", [])
        if not servers:
            logger.warning("No servers found in MCP registry file")
            return

        logger.info(f"Seeding {len(servers)} MCP registry entries...")

        created_count = 0
        updated_count = 0
        error_count = 0

        for server_config in servers:
            try:
                result = _seed_registry_entry(db, server_config)
                if result == "created":
                    created_count += 1
                elif result == "updated":
                    updated_count += 1
            except Exception as e:
                logger.error(
                    f"Error seeding registry entry '{server_config.get('registry_id', 'unknown')}': {e}",
                    exc_info=True
                )
                error_count += 1
                continue

        db.commit()
        logger.info(
            f"MCP registry seeding complete: "
            f"{created_count} created, {updated_count} updated, {error_count} errors"
        )

    except Exception as e:
        logger.error(f"Error seeding MCP registry: {e}", exc_info=True)
        db.rollback()
        raise


def _seed_registry_entry(db: Session, config: dict) -> str:
    """
    Seed or update a single MCP server registry entry.

    Args:
        db: Database session
        config: Server configuration from YAML

    Returns:
        "created" or "updated" indicating action taken
    """
    registry_id = config.get("registry_id")
    if not registry_id:
        raise ValueError("registry_id is required for each server entry")

    # Check if entry already exists
    existing = db.query(MCPServerRegistry).filter(
        MCPServerRegistry.registry_id == registry_id
    ).first()

    # Normalize required_secrets to ensure consistent format
    required_secrets = config.get("required_secrets", [])
    if required_secrets:
        normalized_secrets = []
        for secret in required_secrets:
            if isinstance(secret, dict):
                normalized_secrets.append(secret)
            else:
                # Convert string to dict format
                normalized_secrets.append({
                    "name": str(secret),
                    "description": "",
                    "required": True,
                })
        required_secrets = normalized_secrets

    if existing:
        # Update existing entry
        existing.name = config.get("name", registry_id.split(":")[-1])
        existing.display_name = config.get("display_name", existing.name)
        existing.description = config.get("description")
        existing.source_type = config.get("source_type", "manual")
        existing.source_url = config.get("source_url")
        existing.source_registry = config.get("source_registry")
        existing.install_type = config.get("install_type", "npm")
        existing.install_command = config.get("install_command")
        existing.docker_image = config.get("docker_image")
        existing.transport_type = config.get("transport_type", "stdio")
        existing.required_secrets = required_secrets
        existing.config_schema = config.get("config_schema", {})
        existing.default_config = config.get("default_config", {})
        existing.categories = config.get("categories", [])
        existing.tags = config.get("tags", [])
        existing.is_verified = config.get("is_verified", False)
        existing.is_official = config.get("is_official", False)
        existing.is_active = config.get("is_active", True)
        existing.is_deprecated = config.get("is_deprecated", False)
        existing.deprecation_message = config.get("deprecation_message")

        logger.debug(f"Updated registry entry: {existing.display_name}")
        return "updated"

    else:
        # Create new entry
        entry = MCPServerRegistry(
            registry_id=registry_id,
            name=config.get("name", registry_id.split(":")[-1]),
            display_name=config.get("display_name", config.get("name", registry_id)),
            description=config.get("description"),
            source_type=config.get("source_type", "manual"),
            source_url=config.get("source_url"),
            source_registry=config.get("source_registry"),
            install_type=config.get("install_type", "npm"),
            install_command=config.get("install_command"),
            docker_image=config.get("docker_image"),
            transport_type=config.get("transport_type", "stdio"),
            required_secrets=required_secrets,
            config_schema=config.get("config_schema", {}),
            default_config=config.get("default_config", {}),
            categories=config.get("categories", []),
            tags=config.get("tags", []),
            is_verified=config.get("is_verified", False),
            is_official=config.get("is_official", False),
            popularity_score=config.get("popularity_score", 0),
            is_active=config.get("is_active", True),
            is_deprecated=config.get("is_deprecated", False),
            deprecation_message=config.get("deprecation_message"),
            discovered_at=datetime.now(timezone.utc),
        )

        db.add(entry)
        logger.info(f"  OK: Added registry entry: {entry.display_name}")
        return "created"


def get_registry_stats(db: Session) -> Dict[str, Any]:
    """
    Get statistics about the current registry.

    Args:
        db: Database session

    Returns:
        Dict with registry statistics
    """
    total = db.query(MCPServerRegistry).count()
    official = db.query(MCPServerRegistry).filter(
        MCPServerRegistry.is_official == True
    ).count()
    verified = db.query(MCPServerRegistry).filter(
        MCPServerRegistry.is_verified == True
    ).count()
    active = db.query(MCPServerRegistry).filter(
        MCPServerRegistry.is_active == True
    ).count()

    # Get category counts - categories is JSON, use json_array_elements_text
    from sqlalchemy import func, text
    categories = {}
    try:
        # Use raw SQL for JSON array expansion since SQLAlchemy doesn't have
        # a clean abstraction for json_array_elements_text
        # Note: Using json_array_elements_text (not jsonb) since column is JSON type
        categories_query = text("""
            SELECT category, COUNT(*) as count
            FROM mcp_server_registry,
                 json_array_elements_text(categories) AS category
            WHERE is_active = true
            GROUP BY category
            ORDER BY count DESC
        """)
        categories_result = db.execute(categories_query).fetchall()
        categories = {row[0]: row[1] for row in categories_result}
    except Exception as e:
        logger.warning(f"Could not get category stats: {e}")
        db.rollback()  # Rollback to clear the failed transaction

    return {
        "total": total,
        "official": official,
        "verified": verified,
        "active": active,
        "categories": categories,
    }


# Standalone execution for manual seeding
if __name__ == "__main__":
    from modules.database import SessionLocal

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    )

    logger.info("Starting MCP registry seeding...")

    db = SessionLocal()
    try:
        seed_mcp_registry(db)
        stats = get_registry_stats(db)
        logger.info(f"Registry stats: {stats}")
        logger.info("Seeding completed successfully")
    except Exception as e:
        logger.error(f"Seeding failed: {e}")
        raise
    finally:
        db.close()
