"""
Tool Profile Seeding Module

Seeds tool profiles from imports/system/tool_profiles.yaml into the database.
Tool profiles drive the semantic tool selection system by categorizing tools into tiers:
- core: Always available (Tier 1)
- dynamic: Selected via semantic similarity (Tier 2)
- specialized: Only via explicit search (Tier 3)

Platform-wide profiles (ecosystem_id=NULL) serve as defaults that can be overridden
by ecosystem-specific profiles.
"""

import logging
import yaml
from pathlib import Path
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import Session

from modules.models import ToolProfile

logger = logging.getLogger(__name__)


def load_tool_profile_configs() -> List[Dict[str, Any]]:
    """
    Load tool profile configurations from YAML.

    Returns:
        List of tool profile configuration dicts
    """
    from modules.import_path_resolver import get_system_file
    config_path = get_system_file("tool_profiles.yaml")

    if not config_path.exists():
        logger.info("No tool_profiles.yaml found, skipping tool profile seeding")
        return []

    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        profiles = config.get('tool_profiles', [])
        logger.info(f"Loaded {len(profiles)} tool profiles from YAML")
        return profiles

    except Exception as e:
        logger.error(f"Failed to load tool_profiles.yaml: {e}")
        return []


def seed_tool_profiles(db: Session, ecosystem_id: Optional[int] = None) -> Dict[str, int]:
    """
    Seed tool profiles from YAML configuration.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem ID for scoped profiles.
                      If None, creates platform-wide defaults (ecosystem_id=NULL)

    Returns:
        Dict with counts: {'created': N, 'updated': M, 'skipped': K}
    """
    profiles_config = load_tool_profile_configs()

    if not profiles_config:
        return {'created': 0, 'updated': 0, 'skipped': 0}

    created = 0
    updated = 0
    skipped = 0

    for profile_data in profiles_config:
        try:
            tool_name = profile_data.get('tool_name')
            if not tool_name:
                logger.warning("Tool profile missing 'tool_name', skipping")
                skipped += 1
                continue

            # Check for existing profile (by tool_name + ecosystem_id)
            existing = db.query(ToolProfile).filter(
                ToolProfile.tool_name == tool_name,
                ToolProfile.ecosystem_id == ecosystem_id  # NULL for platform-wide
            ).first()

            if existing:
                # Update existing profile
                existing.tier = profile_data.get('tier', 'dynamic')
                existing.category = profile_data.get('category')
                existing.avg_schema_tokens = profile_data.get('avg_schema_tokens', 300)
                existing.trigger_keywords = profile_data.get('trigger_keywords')
                updated += 1
                logger.debug(f"Updated tool profile: {tool_name}")
            else:
                # Create new profile
                new_profile = ToolProfile(
                    tool_name=tool_name,
                    tier=profile_data.get('tier', 'dynamic'),
                    category=profile_data.get('category'),
                    avg_schema_tokens=profile_data.get('avg_schema_tokens', 300),
                    trigger_keywords=profile_data.get('trigger_keywords'),
                    ecosystem_id=ecosystem_id,  # NULL for platform-wide defaults
                )
                db.add(new_profile)
                created += 1
                logger.debug(f"Created tool profile: {tool_name}")

        except Exception as e:
            logger.error(f"Failed to seed tool profile {profile_data.get('tool_name', 'unknown')}: {e}")
            skipped += 1

    try:
        db.commit()
        logger.info(
            f"Tool profile seeding complete: {created} created, {updated} updated, {skipped} skipped"
        )
    except Exception as e:
        db.rollback()
        logger.error(f"Failed to commit tool profiles: {e}")
        return {'created': 0, 'updated': 0, 'skipped': len(profiles_config), 'error': str(e)}

    return {'created': created, 'updated': updated, 'skipped': skipped}


def seed_platform_tool_profiles(db: Session) -> Dict[str, int]:
    """
    Seed platform-wide tool profiles (ecosystem_id=NULL).

    These serve as defaults that can be overridden by ecosystem-specific profiles.

    Args:
        db: Database session

    Returns:
        Dict with counts
    """
    logger.info("Seeding platform-wide tool profiles (defaults)")
    return seed_tool_profiles(db, ecosystem_id=None)


if __name__ == "__main__":
    # Allow running directly for testing
    import sys
    logging.basicConfig(level=logging.INFO)

    from modules.database import SessionLocal
    db = SessionLocal()
    try:
        result = seed_platform_tool_profiles(db)
        print(f"Result: {result}")
    finally:
        db.close()
