"""
Skill Registry Seeder

Seeds external skill registries from YAML configuration.
Called during database seeding to set up system-wide registries.
"""

import logging
from pathlib import Path
from typing import Any, Dict, List

import yaml
from sqlalchemy.orm import Session

from modules.models import SkillRegistry

logger = logging.getLogger(__name__)

# Default path to skill registries configuration
DEFAULT_CONFIG_PATH = Path(__file__).parent.parent / "imports" / "packages" / "platform" / "system" / "skill_registries.yaml"

# Alternative path used in some project layouts
ALT_CONFIG_PATH = Path(__file__).parent.parent / "imports" / "system" / "skill_registries.yaml"


def load_skill_registries_config(config_path: Path = None) -> List[Dict[str, Any]]:
    """
    Load skill registries configuration from YAML file.

    Args:
        config_path: Path to YAML file (defaults to standard location)

    Returns:
        List of registry configurations
    """
    path = config_path or DEFAULT_CONFIG_PATH

    if not path.exists():
        logger.warning(f"Skill registries config not found at {path}")
        return []

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = yaml.safe_load(f)

        return data.get("registries", [])

    except Exception as e:
        logger.error(f"Failed to load skill registries config: {e}")
        return []


def seed_skill_registries(
    db: Session,
    config_path: Path = None,
    force_update: bool = False,
) -> Dict[str, Any]:
    """
    Seed skill registries from configuration.

    Args:
        db: Database session
        config_path: Path to YAML config (optional)
        force_update: If True, update existing registries

    Returns:
        Dict with seeding statistics
    """
    logger.info("[SKILL_REGISTRIES] Starting skill registry seeding")

    registries_config = load_skill_registries_config(config_path)

    if not registries_config:
        logger.info("[SKILL_REGISTRIES] No registries to seed")
        return {"created": 0, "updated": 0, "skipped": 0}

    stats = {"created": 0, "updated": 0, "skipped": 0, "errors": []}

    for config in registries_config:
        try:
            slug = config.get("slug")
            if not slug:
                logger.warning("[SKILL_REGISTRIES] Skipping registry without slug")
                continue

            # Check if registry exists
            existing = db.query(SkillRegistry).filter(SkillRegistry.slug == slug).first()

            if existing:
                if force_update:
                    # Update existing registry
                    for key, value in config.items():
                        if key != "slug" and hasattr(existing, key):
                            setattr(existing, key, value)
                    stats["updated"] += 1
                    logger.info(f"[SKILL_REGISTRIES] Updated registry: {slug}")
                else:
                    stats["skipped"] += 1
                    logger.debug(f"[SKILL_REGISTRIES] Skipped existing registry: {slug}")
            else:
                # Create new registry
                registry = SkillRegistry(
                    slug=config["slug"],
                    name=config.get("name", config["slug"]),
                    description=config.get("description"),
                    adapter_type=config.get("adapter_type", "clawhub"),
                    base_url=config.get("base_url", ""),
                    api_key_secret=config.get("api_key_secret"),
                    rate_limit_rpm=config.get("rate_limit_rpm", 60),
                    cache_ttl_seconds=config.get("cache_ttl_seconds", 3600),
                    ecosystem_id=config.get("ecosystem_id"),
                    is_system=config.get("is_system", False),
                    is_enabled=config.get("is_enabled", True),
                    health_status="unknown",
                )
                db.add(registry)
                stats["created"] += 1
                logger.info(f"[SKILL_REGISTRIES] Created registry: {slug}")

        except Exception as e:
            logger.error(f"[SKILL_REGISTRIES] Error seeding registry {config.get('slug')}: {e}")
            stats["errors"].append(f"{config.get('slug')}: {str(e)}")

    db.commit()

    logger.info(
        f"[SKILL_REGISTRIES] Seeding complete: "
        f"created={stats['created']}, "
        f"updated={stats['updated']}, "
        f"skipped={stats['skipped']}"
    )

    return stats


def unseed_skill_registries(db: Session, system_only: bool = True) -> Dict[str, Any]:
    """
    Remove seeded skill registries.

    Args:
        db: Database session
        system_only: If True, only remove system registries

    Returns:
        Dict with removal statistics
    """
    query = db.query(SkillRegistry)

    if system_only:
        query = query.filter(SkillRegistry.is_system == True)  # noqa: E712

    count = query.count()
    query.delete(synchronize_session=False)
    db.commit()

    logger.info(f"[SKILL_REGISTRIES] Removed {count} registries")

    return {"removed": count}
