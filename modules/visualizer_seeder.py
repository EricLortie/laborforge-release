"""
Visualizer Preset Seeder

Seeds system-wide audio visualizer presets from YAML configuration.
"""

import logging
from pathlib import Path
from typing import Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import VisualizerPreset

logger = logging.getLogger(__name__)


def _get_visualizer_presets_path():
    """Get format-aware path to visualizer presets."""
    from modules.import_path_resolver import get_system_file
    return get_system_file("visualizer_presets.yaml")


def load_visualizer_presets_yaml() -> dict:
    """Load visualizer presets from YAML file."""
    presets_path = _get_visualizer_presets_path()
    if not presets_path.exists():
        logger.warning(f"Visualizer presets file not found: {presets_path}")
        return {"presets": [], "categories": {}}

    with open(presets_path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {"presets": [], "categories": {}}


def slugify(text: str) -> str:
    """Convert text to URL-safe slug (delegates to the shared slugifier)."""
    from modules.utils.slug_generator import slugify as _shared_slugify
    return _shared_slugify(text, max_length=100)


def seed_visualizer_presets(db: Session, force: bool = False) -> dict:
    """
    Seed visualizer presets from YAML configuration.

    Args:
        db: Database session
        force: If True, update existing presets

    Returns:
        Dict with counts of created/updated/skipped presets
    """
    data = load_visualizer_presets_yaml()
    presets_data = data.get("presets", [])

    stats = {
        "created": 0,
        "updated": 0,
        "skipped": 0,
        "errors": 0,
    }

    for preset_data in presets_data:
        try:
            slug = preset_data.get("slug") or slugify(preset_data["name"])

            # Check if preset already exists
            existing = (
                db.query(VisualizerPreset)
                .filter(
                    VisualizerPreset.ecosystem_id.is_(None),  # System preset
                    VisualizerPreset.slug == slug,
                )
                .first()
            )

            if existing:
                if force:
                    # Update existing preset
                    existing.name = preset_data["name"]
                    existing.description = preset_data.get("description")
                    existing.category = preset_data.get("category", "general")
                    existing.visualizer_type = preset_data["visualizer_type"]
                    existing.config = preset_data["config"]
                    existing.is_default = preset_data.get("is_default", False)
                    existing.is_featured = preset_data.get("is_featured", False)
                    existing.tags = preset_data.get("tags", [])
                    stats["updated"] += 1
                    logger.debug(f"Updated visualizer preset: {slug}")
                else:
                    stats["skipped"] += 1
                    logger.debug(f"Skipped existing visualizer preset: {slug}")
            else:
                # Create new preset
                preset = VisualizerPreset(
                    ecosystem_id=None,  # System-wide
                    name=preset_data["name"],
                    slug=slug,
                    description=preset_data.get("description"),
                    category=preset_data.get("category", "general"),
                    visualizer_type=preset_data["visualizer_type"],
                    config=preset_data["config"],
                    is_default=preset_data.get("is_default", False),
                    is_system=True,
                    is_featured=preset_data.get("is_featured", False),
                    tags=preset_data.get("tags", []),
                )
                db.add(preset)
                stats["created"] += 1
                logger.debug(f"Created visualizer preset: {slug}")

        except Exception as e:
            stats["errors"] += 1
            logger.error(f"Error seeding visualizer preset {preset_data.get('name', 'unknown')}: {e}")

    db.commit()

    logger.info(
        f"Visualizer preset seeding complete: "
        f"{stats['created']} created, {stats['updated']} updated, "
        f"{stats['skipped']} skipped, {stats['errors']} errors"
    )

    return stats


def get_default_preset_config(visualizer_type: str) -> Optional[dict]:
    """
    Get the default preset configuration for a visualizer type.

    Args:
        visualizer_type: Type of visualizer (bars, waveform, etc.)

    Returns:
        Configuration dict or None if not found
    """
    data = load_visualizer_presets_yaml()
    presets = data.get("presets", [])

    for preset in presets:
        if preset.get("visualizer_type") == visualizer_type and preset.get("is_default"):
            return preset.get("config")

    # Fallback to first preset of that type
    for preset in presets:
        if preset.get("visualizer_type") == visualizer_type:
            return preset.get("config")

    return None


def list_preset_categories() -> dict:
    """
    Get all preset categories with descriptions.

    Returns:
        Dict mapping category IDs to descriptions
    """
    data = load_visualizer_presets_yaml()
    return data.get("categories", {})
