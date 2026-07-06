"""
Ontology seeding module.
Seeds base templates and ecosystem-specific ontology versions.

This module:
1. Loads base ontology templates from imports/system/ontology_templates.yaml
2. Resolves template inheritance (child templates extend parent templates)
3. Builds per-ecosystem ontologies by merging base templates with ecosystem customizations
4. Creates OntologyVersion records in the database
"""

import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import yaml
from sqlalchemy.orm import Session

from modules.models import Ecosystem, OntologyVersion

logger = logging.getLogger(__name__)

# Use format-aware path resolution
from modules.import_path_resolver import get_system_file
TEMPLATES_PATH = get_system_file("ontology_templates.yaml")


def deep_merge(base: dict, override: dict) -> dict:
    """
    Deep merge two dictionaries.
    Override values take precedence over base values.
    Lists are concatenated (override appended to base).
    """
    result = base.copy()

    for key, value in override.items():
        if key in result:
            if isinstance(result[key], dict) and isinstance(value, dict):
                result[key] = deep_merge(result[key], value)
            elif isinstance(result[key], list) and isinstance(value, list):
                # For lists, we need to be smarter - merge by name if items have name keys
                if all(isinstance(item, dict) and "name" in item for item in result[key] + value):
                    # Merge by name - override items replace base items with same name
                    merged = {item["name"]: item for item in result[key]}
                    for item in value:
                        if item["name"] in merged:
                            # Deep merge the item
                            merged[item["name"]] = deep_merge(merged[item["name"]], item)
                        else:
                            merged[item["name"]] = item
                    result[key] = list(merged.values())
                else:
                    # Simple concatenation for other lists
                    result[key] = result[key] + value
            else:
                result[key] = value
        else:
            result[key] = value

    return result


def load_ontology_templates() -> dict:
    """Load base ontology templates from YAML."""
    if not TEMPLATES_PATH.exists():
        logger.warning(f"Ontology templates file not found: {TEMPLATES_PATH}")
        return {"templates": {}}

    with open(TEMPLATES_PATH) as f:
        data = yaml.safe_load(f)

    return data or {"templates": {}}


def resolve_template_inheritance(templates: dict, template_name: str, visited: Optional[set] = None) -> dict:
    """
    Resolve template inheritance chain.
    Returns fully merged template with all inherited properties.

    Handles circular inheritance detection.
    """
    if visited is None:
        visited = set()

    if template_name in visited:
        logger.error(f"Circular inheritance detected for template '{template_name}'")
        return {}

    if template_name not in templates:
        logger.warning(f"Template '{template_name}' not found, using base")
        template_name = "base"
        if template_name not in templates:
            logger.error("Base template not found!")
            return {}

    visited.add(template_name)
    template = templates[template_name].copy()

    # Resolve inheritance
    if "extends" in template and template["extends"] in templates:
        parent_name = template["extends"]
        parent = resolve_template_inheritance(templates, parent_name, visited.copy())
        # Merge parent into template (template values override parent)
        template = deep_merge(parent, template)

    # Remove the extends key from the final result
    template.pop("extends", None)

    return template


def build_ecosystem_ontology(
    ecosystem: Ecosystem,
    templates: dict
) -> Optional[dict]:
    """
    Build complete ontology for an ecosystem by merging:
    1. Base template (from ecosystem.settings.ontology.base_template)
    2. Custom entity types
    3. Custom relationship types
    4. Custom terminology

    Returns None if ontology is not enabled for this ecosystem.
    """
    settings = ecosystem.settings or {}
    ontology_settings = settings.get("ontology", {})

    if not ontology_settings.get("enabled", False):
        return None

    # Start with base template
    base_template_name = ontology_settings.get("base_template")
    if base_template_name and base_template_name in templates:
        schema = resolve_template_inheritance(templates, base_template_name)
    else:
        # No template specified or template not found - use base
        schema = resolve_template_inheritance(templates, "base")

    # Merge custom entity types
    custom_entities = ontology_settings.get("custom_entity_types", [])
    if custom_entities:
        existing_names = {e["name"] for e in schema.get("entity_types", [])}
        for entity in custom_entities:
            if entity["name"] in existing_names:
                # Update existing entity type
                for i, e in enumerate(schema["entity_types"]):
                    if e["name"] == entity["name"]:
                        schema["entity_types"][i] = deep_merge(e, entity)
                        break
            else:
                # Add new entity type
                schema.setdefault("entity_types", []).append(entity)

    # Merge custom relationship types
    custom_rels = ontology_settings.get("custom_relationship_types", [])
    if custom_rels:
        existing_names = {r["name"] for r in schema.get("relationship_types", [])}
        for rel in custom_rels:
            if rel["name"] in existing_names:
                # Update existing relationship type
                for i, r in enumerate(schema["relationship_types"]):
                    if r["name"] == rel["name"]:
                        schema["relationship_types"][i] = deep_merge(r, rel)
                        break
            else:
                # Add new relationship type
                schema.setdefault("relationship_types", []).append(rel)

    # Merge terminology
    custom_terminology = ontology_settings.get("custom_terminology", {})
    schema["terminology"] = {
        **schema.get("terminology", {}),
        **custom_terminology
    }

    # Merge extraction config (ecosystem overrides template)
    template_extraction_config = schema.get("extraction_config", {})
    ecosystem_extraction_config = ontology_settings.get("extraction_config", {})
    schema["extraction_config"] = {
        **template_extraction_config,
        **ecosystem_extraction_config
    }

    # Add metadata
    schema["_metadata"] = {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "base_template": base_template_name,
        "built_at": datetime.now(timezone.utc).isoformat()
    }

    return schema


def seed_ontology_versions(db: Session) -> None:
    """
    Seed ontology versions for all ecosystems with ontology enabled.
    Creates an active OntologyVersion record for each ecosystem.
    """
    logger.info("Seeding ontology versions...")

    # Load templates
    template_data = load_ontology_templates()
    templates = template_data.get("templates", {})

    if not templates:
        logger.warning("No ontology templates found, skipping ontology seeding")
        return

    logger.info(f"Loaded {len(templates)} ontology templates: {list(templates.keys())}")

    # Get all ecosystems
    ecosystems = db.query(Ecosystem).all()
    created_count = 0
    skipped_count = 0

    for ecosystem in ecosystems:
        settings = ecosystem.settings or {}
        ontology_settings = settings.get("ontology", {})

        if not ontology_settings.get("enabled", False):
            logger.debug(f"Ontology disabled for {ecosystem.slug}, skipping")
            skipped_count += 1
            continue

        # Check if active version already exists
        existing = db.query(OntologyVersion).filter(
            OntologyVersion.ecosystem_id == ecosystem.id,
            OntologyVersion.is_active == True
        ).first()

        if existing:
            logger.debug(f"Active ontology version already exists for {ecosystem.slug} (v{existing.version})")
            skipped_count += 1
            continue

        # Build ontology schema
        schema = build_ecosystem_ontology(ecosystem, templates)
        if not schema:
            logger.debug(f"No ontology schema built for {ecosystem.slug}")
            skipped_count += 1
            continue

        # Determine version from schema or default
        version = schema.get("version", "1.0.0")
        base_template = ontology_settings.get("base_template")

        # Create version record
        ontology_version = OntologyVersion(
            ecosystem_id=ecosystem.id,
            version=version,
            base_template=base_template,
            schema_json=schema,
            is_active=True,
            is_draft=False,
            activated_at=datetime.now(timezone.utc)
        )
        db.add(ontology_version)
        created_count += 1

        entity_count = len(schema.get("entity_types", []))
        rel_count = len(schema.get("relationship_types", []))
        logger.info(
            f"Created ontology v{version} for {ecosystem.slug} "
            f"(template: {base_template or 'base'}, "
            f"{entity_count} entity types, {rel_count} relationship types)"
        )

    db.commit()
    logger.info(f"Ontology seeding complete: {created_count} created, {skipped_count} skipped")


def reseed_ontology_version(db: Session, ecosystem_id: int, force: bool = False) -> Optional[OntologyVersion]:
    """
    Reseed ontology for a specific ecosystem.

    Args:
        db: Database session
        ecosystem_id: ID of the ecosystem to reseed
        force: If True, deactivate existing version and create new one

    Returns:
        The created OntologyVersion or None if skipped
    """
    ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
    if not ecosystem:
        logger.error(f"Ecosystem {ecosystem_id} not found")
        return None

    settings = ecosystem.settings or {}
    ontology_settings = settings.get("ontology", {})

    if not ontology_settings.get("enabled", False):
        logger.warning(f"Ontology not enabled for {ecosystem.slug}")
        return None

    # Check existing
    existing = db.query(OntologyVersion).filter(
        OntologyVersion.ecosystem_id == ecosystem.id,
        OntologyVersion.is_active == True
    ).first()

    if existing and not force:
        logger.info(f"Active ontology exists for {ecosystem.slug}, use force=True to replace")
        return existing

    if existing and force:
        # Deactivate existing
        existing.is_active = False
        logger.info(f"Deactivated existing ontology v{existing.version} for {ecosystem.slug}")

    # Load templates and build schema
    template_data = load_ontology_templates()
    templates = template_data.get("templates", {})

    schema = build_ecosystem_ontology(ecosystem, templates)
    if not schema:
        logger.error(f"Failed to build ontology schema for {ecosystem.slug}")
        return None

    # Determine new version
    if existing:
        # Increment patch version
        parts = existing.version.split(".")
        parts[-1] = str(int(parts[-1]) + 1)
        new_version = ".".join(parts)
    else:
        new_version = schema.get("version", "1.0.0")

    # Create new version
    ontology_version = OntologyVersion(
        ecosystem_id=ecosystem.id,
        version=new_version,
        base_template=ontology_settings.get("base_template"),
        schema_json=schema,
        is_active=True,
        is_draft=False,
        activated_at=datetime.now(timezone.utc)
    )
    db.add(ontology_version)
    db.commit()

    logger.info(f"Created ontology v{new_version} for {ecosystem.slug}")
    return ontology_version


def seed_ontology_system(db: Session) -> None:
    """Main entry point for ontology seeding."""
    seed_ontology_versions(db)
