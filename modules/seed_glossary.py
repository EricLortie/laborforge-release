"""
Glossary Seeder

Seeds platform-wide glossary terms from YAML configuration.
These terms are available to all ecosystems and provide foundational
vocabulary definitions for agents.

Platform terms have ecosystem_id=NULL and cannot be overridden by
ecosystem-specific terms—they cascade to all ecosystems.
"""

import logging
from pathlib import Path
from typing import Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import GlossaryTerm
from modules.services.glossary_service import GlossaryService

logger = logging.getLogger(__name__)


def seed_platform_glossary(db: Session, yaml_path: Optional[str] = None) -> dict:
    """
    Seed platform-wide glossary terms from YAML.

    Args:
        db: Database session
        yaml_path: Optional custom path to glossary YAML

    Returns:
        Dict with counts: created, updated, skipped, errors
    """
    logger.info("Seeding platform glossary terms...")

    # Default path (format-aware)
    if not yaml_path:
        from modules.import_path_resolver import get_system_file
        yaml_path = get_system_file("glossary_terms.yaml")

    yaml_path = Path(yaml_path)
    if not yaml_path.exists():
        logger.warning(f"Glossary YAML not found at {yaml_path}")
        return {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    # Load YAML
    with open(yaml_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    terms = data.get("terms", [])
    if not terms:
        logger.info("No terms found in glossary YAML")
        return {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    # Use service with no ecosystem (platform-wide)
    service = GlossaryService(db, ecosystem_id=None)

    stats = {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    for term_data in terms:
        try:
            term_name = term_data.get("term")
            if not term_name:
                logger.warning("Skipping term with no name")
                stats["skipped"] += 1
                continue

            definition = term_data.get("definition", "").strip()
            if not definition:
                logger.warning(f"Skipping term '{term_name}' with no definition")
                stats["skipped"] += 1
                continue

            # Check if term already exists
            existing = service.lookup_term(term_name)

            result = service.add_term(
                term=term_name,
                definition=definition,
                short_definition=term_data.get("short_definition"),
                aliases=term_data.get("aliases", []),
                domain=term_data.get("domain"),
                example=term_data.get("example"),
                broader_term=term_data.get("broader_term"),
                tags=term_data.get("tags", []),
                status="approved",
                source_type="system",
                source_id="glossary_terms.yaml",
                platform_wide=True,  # This makes ecosystem_id=NULL
            )

            if result.get("created"):
                stats["created"] += 1
                logger.debug(f"Created platform term: {term_name}")
            else:
                stats["updated"] += 1
                logger.debug(f"Updated platform term: {term_name}")

        except Exception as e:
            logger.error(f"Error seeding term '{term_data.get('term', 'unknown')}': {e}")
            stats["errors"] += 1

    logger.info(
        f"Platform glossary seeding complete: "
        f"{stats['created']} created, {stats['updated']} updated, "
        f"{stats['skipped']} skipped, {stats['errors']} errors"
    )

    return stats


def seed_ecosystem_glossary(
    db: Session,
    ecosystem_id: int,
    yaml_path: str
) -> dict:
    """
    Seed ecosystem-specific glossary terms from YAML.

    Args:
        db: Database session
        ecosystem_id: Target ecosystem
        yaml_path: Path to ecosystem glossary YAML

    Returns:
        Dict with counts: created, updated, skipped, errors
    """
    logger.info(f"Seeding glossary for ecosystem {ecosystem_id}...")

    yaml_path = Path(yaml_path)
    if not yaml_path.exists():
        logger.warning(f"Ecosystem glossary YAML not found at {yaml_path}")
        return {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    # Load YAML
    with open(yaml_path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    terms = data.get("terms", [])
    if not terms:
        logger.info("No terms found in ecosystem glossary YAML")
        return {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    # Use service with ecosystem
    service = GlossaryService(db, ecosystem_id=ecosystem_id)

    stats = {"created": 0, "updated": 0, "skipped": 0, "errors": 0}

    for term_data in terms:
        try:
            term_name = term_data.get("term")
            if not term_name:
                stats["skipped"] += 1
                continue

            definition = term_data.get("definition", "").strip()
            if not definition:
                stats["skipped"] += 1
                continue

            result = service.add_term(
                term=term_name,
                definition=definition,
                short_definition=term_data.get("short_definition"),
                aliases=term_data.get("aliases", []),
                domain=term_data.get("domain"),
                example=term_data.get("example"),
                broader_term=term_data.get("broader_term"),
                tags=term_data.get("tags", []),
                status="approved",
                source_type="import",
                source_id=str(yaml_path),
                platform_wide=False,  # Ecosystem-specific
            )

            if result.get("created"):
                stats["created"] += 1
            else:
                stats["updated"] += 1

        except Exception as e:
            logger.error(f"Error seeding ecosystem term: {e}")
            stats["errors"] += 1

    logger.info(
        f"Ecosystem glossary seeding complete: "
        f"{stats['created']} created, {stats['updated']} updated"
    )

    return stats


if __name__ == "__main__":
    # CLI for testing
    import sys
    logging.basicConfig(level=logging.INFO)

    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        stats = seed_platform_glossary(db)
        print(f"Seeded platform glossary: {stats}")
    finally:
        db.close()
