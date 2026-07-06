"""
Skill Seeding Module.

Seeds system and ecosystem skills from package directory structures under
`imports/packages/platform/...`.
"""

import json
import logging
import yaml
from pathlib import Path
from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session
from slugify import slugify

from modules.models import Skill, Ecosystem
from modules.utils.text_normalization import normalize_yaml_prose
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


def load_skills_from_package(package_path: Path) -> List[Dict[str, Any]]:
    """
    Load skills from a package directory structure.

    Args:
        package_path: Path to the skills package directory

    Returns:
        List of skill configuration dictionaries
    """
    skills = []

    if not package_path.exists() or not package_path.is_dir():
        return skills

    try:
        index_path = package_path / "index.json"
        if index_path.exists():
            with open(index_path, 'r', encoding='utf-8') as f:
                index = json.load(f)
            categories = index.get('categories', [])
        else:
            logger.warning(
                "Skills package at %s is missing root index.json; falling back to directory scan",
                package_path,
            )
            categories = [
                {
                    "name": child.name,
                    "path": child.name,
                }
                for child in sorted(package_path.iterdir())
                if child.is_dir() and not child.name.startswith("_")
            ]

        seen_slugs = set()

        def _append_skill_from_file(skill_file: Path) -> None:
            with open(skill_file, 'r', encoding='utf-8') as f:
                skill_config = yaml.safe_load(f)
            if not skill_config:
                return
            slug = skill_config.get("slug")
            if slug and slug in seen_slugs:
                return
            if slug:
                seen_slugs.add(slug)
            skills.append(skill_config)

        for category_info in categories:
            category_path = category_info.get('path', category_info.get('name', ''))
            if category_path.endswith('/'):
                category_path = category_path[:-1]

            category_dir = package_path / category_path

            if not category_dir.exists() or not category_dir.is_dir():
                continue

            # Load category index
            category_index_path = category_dir / "index.json"
            if category_index_path.exists():
                with open(category_index_path, 'r', encoding='utf-8') as f:
                    category_index = json.load(f)

                # Load each skill file
                indexed_files = set()
                for skill_info in category_index.get('skills', []):
                    config_file = skill_info.get('config_file')
                    if not config_file:
                        continue

                    skill_file = category_dir / config_file
                    indexed_files.add(config_file)
                    if skill_file.exists():
                        _append_skill_from_file(skill_file)
                    else:
                        logger.warning(
                            "Skill index references missing config file: %s",
                            skill_file,
                        )

                # Auto-include stray YAML files so stale indexes do not silently erase skills.
                for skill_file in sorted(category_dir.glob("*.yaml")):
                    if skill_file.name == "index.yaml" or skill_file.name in indexed_files:
                        continue
                    logger.warning(
                        "Auto-including unindexed skill file: %s",
                        skill_file,
                    )
                    _append_skill_from_file(skill_file)
            else:
                # No category index, load all YAML files
                for skill_file in category_dir.glob("*.yaml"):
                    if skill_file.name == "index.yaml":
                        continue
                    try:
                        _append_skill_from_file(skill_file)
                    except Exception as e:
                        logger.warning(f"Failed to load skill from {skill_file}: {e}")

        logger.info(f"Loaded {len(skills)} skills from package at {package_path}")

    except Exception as e:
        logger.warning(f"Failed to load skills package from {package_path}: {e}")

    return skills


def load_skills_from_yaml(yaml_path: Path) -> List[Dict[str, Any]]:
    """
    Load skills from a monolithic YAML file (legacy format).

    Args:
        yaml_path: Path to the skills.yaml file

    Returns:
        List of skill configuration dictionaries
    """
    skills = []

    if not yaml_path.exists():
        return skills

    try:
        with open(yaml_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)

        if config and 'skills' in config:
            skills = config['skills']
            logger.info(f"Loaded {len(skills)} skills from {yaml_path.name}")

    except Exception as e:
        logger.warning(f"Failed to load skills from {yaml_path}: {e}")

    return skills


def load_system_skill_configs() -> List[Dict[str, Any]]:
    """
    Load system skill configurations from the platform package.

    Returns:
        List of skill configuration dictionaries
    """
    from modules.import_path_resolver import get_system_path

    skills = []

    skills_dir = get_system_path() / "skills"
    if not skills_dir.exists():
        logger.warning("System skills directory not found: %s", skills_dir)
        return []

    return load_skills_from_package(skills_dir)


def load_ecosystem_skill_configs(ecosystem_slug: str) -> List[Dict[str, Any]]:
    """
    Load ecosystem-specific skill configurations from the platform package.

    Args:
        ecosystem_slug: The ecosystem's slug

    Returns:
        List of skill configuration dictionaries
    """
    from modules.import_path_resolver import get_ecosystems_path

    ecosystem_dir = get_ecosystems_path() / ecosystem_slug
    skills_dir = ecosystem_dir / "skills"
    if not skills_dir.exists():
        logger.debug("No ecosystem skills directory for %s", ecosystem_slug)
        return []

    return load_skills_from_package(skills_dir)


def _create_or_update_skill(
    db: Session,
    skill_config: Dict[str, Any],
    ecosystem_id: int,
    is_system: bool = False
) -> tuple[str, Optional[Skill]]:
    """
    Create or update a skill from configuration.

    Args:
        db: Database session
        skill_config: Skill configuration dictionary
        ecosystem_id: ID of the ecosystem
        is_system: Whether this is a system skill

    Returns:
        Tuple of (status, skill) where status is 'created', 'updated', or 'skipped'
    """
    slug = skill_config.get('slug')
    if not slug:
        # Generate slug from name if not provided
        name = skill_config.get('name', '')
        slug = slugify(name) if name else None

    if not slug:
        logger.warning("Skill config missing slug and name, skipping")
        return ('skipped', None)

    # Check required fields
    prompt_template = skill_config.get('prompt_template')
    if not prompt_template:
        logger.warning(f"Skill '{slug}' missing prompt_template, skipping")
        return ('skipped', None)

    name = skill_config.get('name', slug.replace('-', ' ').title())

    # Check if skill already exists
    existing_skill = db.query(Skill).filter(
        Skill.ecosystem_id == ecosystem_id,
        Skill.slug == slug
    ).first()

    # Prepare skill data
    # System skills should be published and listed by default for public discovery
    skill_data = {
        # Identity
        'slug': slug,
        'name': name,
        'description': normalize_yaml_prose(skill_config.get('description', '')),
        'category': skill_config.get('category'),
        'version': skill_config.get('version', '1.0.0'),
        'author': skill_config.get('author'),
        'tags': skill_config.get('tags', []),
        'icon': skill_config.get('icon'),

        # Template
        'prompt_template': prompt_template,
        'input_schema': skill_config.get('input_schema', {}),
        'output_schema': skill_config.get('output_schema'),
        'output_format': skill_config.get('output_format'),

        # Dependencies
        'required_tools': skill_config.get('required_tools', []),
        'required_capabilities': skill_config.get('required_capabilities', []),

        # Plugin backend: "plugin:<slug>.<entry_point>" -> compute via a tenant
        # plugin instead of prompting an LLM (docs/plans/TENANT_PLUGIN_SYSTEM.md §3).
        'backend': skill_config.get('backend'),

        # Access & Visibility
        'visibility': skill_config.get('visibility', 'system' if is_system else 'ecosystem'),
        'is_system': is_system,
        'is_active': skill_config.get('is_active', True),

        # Discovery & Publishing
        'is_published': skill_config.get('is_published', True if is_system else False),
        'listed': skill_config.get('listed', True),
        'featured': skill_config.get('featured', False),
        'verified': skill_config.get('verified', True if is_system else False),
        'indexable': skill_config.get('indexable', False),

        # Fork Policy
        'fork_policy': skill_config.get('fork_policy', 'with_attribution'),
        'attribution_required': skill_config.get('attribution_required', True),
    }

    if existing_skill:
        # Update existing skill
        for key, value in skill_data.items():
            setattr(existing_skill, key, value)
        existing_skill.updated_at = datetime.now(timezone.utc)

        logger.debug(f"Updated skill: {slug}")
        return ('updated', existing_skill)
    else:
        # Create new skill
        skill = Skill(
            ecosystem_id=ecosystem_id,
            **skill_data
        )
        db.add(skill)

        logger.debug(f"Created skill: {slug}")
        return ('created', skill)


def seed_system_skills(db: Session) -> Dict[str, Any]:
    """
    Seed system default skills for ecosystem 1 (admin).

    These skills are marked as is_system=True and visibility='system'
    to make them available to all ecosystems through cascading resolution.

    Args:
        db: Database session

    Returns:
        Dict with seeding statistics
    """
    result = {
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "errors": [],
        "total": 0
    }

    try:
        # Get ecosystem 1 (admin/system ecosystem)
        system_ecosystem = db.query(Ecosystem).filter(
            Ecosystem.id == ADMIN_ECOSYSTEM_ID
        ).first()

        if not system_ecosystem:
            logger.error("Ecosystem 1 not found, cannot seed system skills")
            result["errors"].append("Ecosystem 1 not found")
            return result

        # Load skill configurations
        skill_configs = load_system_skill_configs()
        if not skill_configs:
            logger.info("No system skills to seed")
            return result

        logger.info(f"Seeding {len(skill_configs)} system skills for ecosystem 1...")
        result["total"] = len(skill_configs)

        for config in skill_configs:
            try:
                status, skill = _create_or_update_skill(
                    db=db,
                    skill_config=config,
                    ecosystem_id=ADMIN_ECOSYSTEM_ID,
                    is_system=True
                )

                if status == 'created':
                    result["created"] += 1
                elif status == 'updated':
                    result["updated"] += 1
                else:
                    result["skipped"] += 1

            except Exception as e:
                slug = config.get('slug', 'unknown')
                logger.error(f"Failed to seed skill '{slug}': {e}")
                result["errors"].append(f"{slug}: {str(e)}")
                result["skipped"] += 1

        db.commit()
        logger.info(
            f"System skills seeding completed: "
            f"{result['created']} created, "
            f"{result['updated']} updated, "
            f"{result['skipped']} skipped"
        )

    except Exception as e:
        logger.error(f"System skills seeding failed: {e}")
        db.rollback()
        result["errors"].append(str(e))

    return result


def seed_ecosystem_skills(db: Session, ecosystem_id: int, ecosystem_slug: str) -> Dict[str, Any]:
    """
    Seed skills for a specific ecosystem.

    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem
        ecosystem_slug: Slug of the ecosystem

    Returns:
        Dict with seeding statistics
    """
    result = {
        "ecosystem": ecosystem_slug,
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "errors": [],
        "total": 0
    }

    try:
        # Load skill configurations
        skill_configs = load_ecosystem_skill_configs(ecosystem_slug)
        if not skill_configs:
            logger.debug(f"No skills to seed for ecosystem '{ecosystem_slug}'")
            return result

        logger.info(f"Seeding {len(skill_configs)} skills for ecosystem '{ecosystem_slug}'...")
        result["total"] = len(skill_configs)

        for config in skill_configs:
            try:
                status, skill = _create_or_update_skill(
                    db=db,
                    skill_config=config,
                    ecosystem_id=ecosystem_id,
                    is_system=False
                )

                if status == 'created':
                    result["created"] += 1
                elif status == 'updated':
                    result["updated"] += 1
                else:
                    result["skipped"] += 1

            except Exception as e:
                slug = config.get('slug', 'unknown')
                logger.error(f"Failed to seed skill '{slug}' for ecosystem '{ecosystem_slug}': {e}")
                result["errors"].append(f"{slug}: {str(e)}")
                result["skipped"] += 1

        db.commit()
        logger.info(
            f"Ecosystem '{ecosystem_slug}' skills seeding completed: "
            f"{result['created']} created, "
            f"{result['updated']} updated, "
            f"{result['skipped']} skipped"
        )

    except Exception as e:
        logger.error(f"Ecosystem '{ecosystem_slug}' skills seeding failed: {e}")
        db.rollback()
        result["errors"].append(str(e))

    return result


def seed_all_ecosystem_skills(db: Session) -> Dict[str, Any]:
    """
    Seed skills for all ecosystems that have skills configurations.

    Checks for both package structure and legacy YAML files.

    Args:
        db: Database session

    Returns:
        Dict with aggregated seeding statistics
    """
    from modules.import_path_resolver import get_ecosystems_path

    result = {
        "ecosystems_processed": 0,
        "total_created": 0,
        "total_updated": 0,
        "total_skipped": 0,
        "errors": [],
        "details": {}
    }

    ecosystems_dir = get_ecosystems_path()

    if not ecosystems_dir.exists():
        logger.warning("Ecosystems directory not found")
        return result

    # Find all ecosystem directories with skills
    for ecosystem_dir in ecosystems_dir.iterdir():
        if not ecosystem_dir.is_dir():
            continue

        # Check for package-based skill directories only.
        skills_pkg = ecosystem_dir / "skills"
        has_skills = skills_pkg.exists() and any(skills_pkg.rglob("*.yaml"))

        if not has_skills:
            continue

        ecosystem_slug = ecosystem_dir.name

        # Get ecosystem from database
        ecosystem = db.query(Ecosystem).filter(
            Ecosystem.slug == ecosystem_slug
        ).first()

        if not ecosystem:
            logger.warning(f"Ecosystem '{ecosystem_slug}' not found in database, skipping skills")
            continue

        # Seed skills for this ecosystem
        eco_result = seed_ecosystem_skills(db, ecosystem.id, ecosystem_slug)

        result["ecosystems_processed"] += 1
        result["total_created"] += eco_result["created"]
        result["total_updated"] += eco_result["updated"]
        result["total_skipped"] += eco_result["skipped"]
        result["details"][ecosystem_slug] = eco_result

        if eco_result["errors"]:
            result["errors"].extend([
                f"{ecosystem_slug}: {e}" for e in eco_result["errors"]
            ])

    return result


def seed_skills(db: Session) -> Dict[str, Any]:
    """
    Main entry point for seeding all skills (system and ecosystem).

    Args:
        db: Database session

    Returns:
        Dict with comprehensive seeding statistics
    """
    logger.info("=== SEEDING SKILLS ===")

    result = {
        "system": {},
        "ecosystems": {},
        "total_created": 0,
        "total_updated": 0,
        "total_skipped": 0,
        "errors": []
    }

    # 1. Seed system skills first
    logger.info("Seeding system skills...")
    system_result = seed_system_skills(db)
    result["system"] = system_result
    result["total_created"] += system_result["created"]
    result["total_updated"] += system_result["updated"]
    result["total_skipped"] += system_result["skipped"]
    result["errors"].extend(system_result.get("errors", []))

    # 2. Seed ecosystem-specific skills
    logger.info("Seeding ecosystem-specific skills...")
    ecosystem_result = seed_all_ecosystem_skills(db)
    result["ecosystems"] = ecosystem_result
    result["total_created"] += ecosystem_result["total_created"]
    result["total_updated"] += ecosystem_result["total_updated"]
    result["total_skipped"] += ecosystem_result["total_skipped"]
    result["errors"].extend(ecosystem_result.get("errors", []))

    logger.info(
        f"=== SKILLS SEEDING COMPLETE: "
        f"{result['total_created']} created, "
        f"{result['total_updated']} updated, "
        f"{result['total_skipped']} skipped ==="
    )

    return result
