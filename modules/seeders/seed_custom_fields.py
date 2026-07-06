# modules/seeders/seed_custom_fields.py
"""
Seeder for custom field definitions.

Reads custom_fields from ecosystem YAML files and creates
CustomFieldDefinition records for per-ecosystem custom fields.
"""

import logging
from pathlib import Path
from typing import Dict, Any, List, Optional
import yaml
from sqlalchemy.orm import Session

from modules.models import (
    Ecosystem,
    CustomFieldDefinition,
    CustomFieldSet,
)

logger = logging.getLogger(__name__)


def _load_ecosystem_config(ecosystem_slug: str) -> Optional[Dict[str, Any]]:
    """
    Load ecosystem configuration from YAML file.
    """
    imports_base = Path(__file__).parent.parent.parent / "imports" / "packages" / "platform" / "ecosystems"
    ecosystem_dir = imports_base / ecosystem_slug
    ecosystem_file = ecosystem_dir / "ecosystem.yaml"

    if not ecosystem_file.exists():
        logger.debug(f"No ecosystem.yaml found for {ecosystem_slug}")
        return None

    try:
        with open(ecosystem_file, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f) or {}
    except Exception as e:
        logger.warning(f"Error loading ecosystem config for {ecosystem_slug}: {e}")
        return None


def seed_custom_field_definitions(
    db: Session,
    ecosystem: Ecosystem,
    custom_fields_config: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    Seed custom field definitions for an ecosystem.

    Args:
        db: Database session
        ecosystem: Ecosystem to configure
        custom_fields_config: Dict mapping entity_type to list of field configs

    Returns:
        Summary of seeding operation

    Example custom_fields from ecosystem.yaml:
        custom_fields:
          conversation:
            - name: deal_stage
              type: select
              label: "Deal Stage"
              options: [discovery, qualification, proposal]
              extraction_hint: "Infer deal stage from conversation"
              auto_extract: true
              visibility: ecosystem
              writable_by: [admin, agent]
    """
    result = {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "fields_created": 0,
        "fields_updated": 0,
        "errors": [],
    }

    for entity_type, fields in custom_fields_config.items():
        # Skip non-field keys like "inherit_from"
        if not isinstance(fields, list):
            continue

        for field_config in fields:
            try:
                _seed_field_definition(db, ecosystem.id, entity_type, field_config, result)
            except Exception as e:
                logger.error(f"Error seeding custom field {field_config.get('name')} for {ecosystem.slug}: {e}")
                result["errors"].append({
                    "entity_type": entity_type,
                    "field": field_config.get("name"),
                    "error": str(e),
                })

    db.commit()

    logger.info(
        f"Custom field seeding for {ecosystem.slug}: "
        f"{result['fields_created']} created, {result['fields_updated']} updated, "
        f"{len(result['errors'])} errors"
    )

    return result


def _seed_field_definition(
    db: Session,
    ecosystem_id: int,
    entity_type: str,
    config: Dict[str, Any],
    result: Dict[str, Any],
    field_set_key: Optional[str] = None,
) -> None:
    """Seed a single field definition.

    ``field_set_key`` tags the field as belonging to a content type (see
    seed_content_types); None = a base field that always applies.
    """
    field_name = config.get("name")
    if not field_name:
        result["errors"].append({"error": "Field name is required"})
        return

    # Check for existing definition
    existing = db.query(CustomFieldDefinition).filter(
        CustomFieldDefinition.ecosystem_id == ecosystem_id,
        CustomFieldDefinition.entity_type == entity_type,
        CustomFieldDefinition.field_name == field_name,
    ).first()

    # Build field definition attributes
    field_type = config.get("type", "text")
    display_name = config.get("label", config.get("display_name", field_name.replace("_", " ").title()))
    description = config.get("description")

    # Build value schema from config
    value_schema = _build_value_schema(config)

    # Build UI config
    ui_config = config.get("ui", {})
    if "options" in config and "options" not in ui_config:
        # Move options to ui_config for select fields
        ui_config["options"] = _normalize_options(config["options"])

    # Build writable_by list
    writable_by = config.get("writable_by", ["admin"])
    if isinstance(writable_by, str):
        writable_by = [writable_by]

    # Extract other attributes
    attrs = {
        "display_name": display_name,
        "description": description,
        "field_type": field_type,
        "value_schema": value_schema,
        "default_value": config.get("default"),
        "is_required": config.get("required", False),
        "reference_type": config.get("reference_type"),
        "ontology_type": config.get("ontology_type"),
        "visibility": config.get("visibility", "ecosystem"),
        "value_visibility": config.get("value_visibility"),
        "writable_by": writable_by,
        "audit_changes": config.get("audit_changes", False),
        "immutable_after_hours": _parse_duration_hours(config.get("immutable_after")),
        "extraction_hint": config.get("extraction_hint"),
        "auto_extract": config.get("auto_extract", False),
        "auto_link_ontology": config.get("auto_link", config.get("auto_link_ontology", False)),
        "track_in_memory": config.get("track_in_memory", False),
        "memory_importance": config.get("memory_importance", 0.5),
        "is_searchable": config.get("searchable", False),
        "is_filterable": config.get("filterable", True),
        "ui_config": ui_config if ui_config else None,
        "sort_order": config.get("sort_order", 0),
        "is_active": config.get("active", True),
        "field_set_key": field_set_key,
        "federation_sync": config.get("federation", {}).get("sync", False) if isinstance(config.get("federation"), dict) else False,
        "federation_value_sync": config.get("federation", {}).get("value_sync") if isinstance(config.get("federation"), dict) else None,
    }

    if existing:
        # Update existing
        for key, value in attrs.items():
            if value is not None:
                setattr(existing, key, value)
        result["fields_updated"] += 1
    else:
        # Create new
        new_definition = CustomFieldDefinition(
            ecosystem_id=ecosystem_id,
            entity_type=entity_type,
            field_name=field_name,
            **{k: v for k, v in attrs.items() if v is not None},
        )
        db.add(new_definition)
        result["fields_created"] += 1


def _build_value_schema(config: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Build JSON Schema from field config."""
    field_type = config.get("type", "text")
    schema: Dict[str, Any] = {}

    if field_type == "text":
        schema["type"] = "string"
        if "max_length" in config:
            schema["maxLength"] = config["max_length"]
        if "min_length" in config:
            schema["minLength"] = config["min_length"]
        if "pattern" in config:
            schema["pattern"] = config["pattern"]

    elif field_type == "textarea":
        schema["type"] = "string"

    elif field_type == "number":
        schema["type"] = "number"
        if "minimum" in config:
            schema["minimum"] = config["minimum"]
        if "maximum" in config:
            schema["maximum"] = config["maximum"]

    elif field_type == "boolean":
        schema["type"] = "boolean"

    elif field_type == "date":
        schema["type"] = "string"
        schema["format"] = "date"

    elif field_type == "datetime":
        schema["type"] = "string"
        schema["format"] = "date-time"

    elif field_type == "select":
        schema["type"] = "string"
        options = config.get("options", [])
        if options:
            schema["enum"] = _extract_option_values(options)

    elif field_type == "multi_select":
        schema["type"] = "array"
        options = config.get("options", [])
        if options:
            schema["items"] = {"type": "string", "enum": _extract_option_values(options)}

    elif field_type == "reference":
        schema["type"] = "integer"

    elif field_type == "ontology_reference":
        schema["type"] = "integer"

    elif field_type == "json":
        if "schema" in config:
            return config["schema"]
        schema["type"] = "object"

    elif field_type == "array":
        schema["type"] = "array"
        if "items" in config:
            schema["items"] = config["items"]

    # Merge with explicit validation config
    if "validation" in config:
        schema.update(config["validation"])

    return schema if schema else None


def _normalize_options(options: List[Any]) -> List[Dict[str, Any]]:
    """Normalize options to [{value, label}] format."""
    result = []
    for opt in options:
        if isinstance(opt, dict):
            result.append({
                "value": opt.get("value", str(opt)),
                "label": opt.get("label", str(opt.get("value", opt))),
                **({"color": opt["color"]} if "color" in opt else {}),
            })
        else:
            result.append({"value": str(opt), "label": str(opt)})
    return result


def _extract_option_values(options: List[Any]) -> List[str]:
    """Extract just the values from options list."""
    values = []
    for opt in options:
        if isinstance(opt, dict):
            values.append(opt.get("value", str(opt)))
        else:
            values.append(str(opt))
    return values


def _parse_duration_hours(duration: Optional[str]) -> Optional[int]:
    """Parse duration string like '72h' or '7d' to hours."""
    if not duration:
        return None

    duration = duration.strip().lower()

    try:
        if duration.endswith("h"):
            return int(duration[:-1])
        elif duration.endswith("d"):
            return int(duration[:-1]) * 24
        elif duration.endswith("w"):
            return int(duration[:-1]) * 24 * 7
        else:
            return int(duration)
    except ValueError:
        logger.warning(f"Invalid duration format: {duration}")
        return None


def seed_content_types(
    db: Session,
    ecosystem: Ecosystem,
    content_types_config: Dict[str, List[Dict[str, Any]]],
) -> Dict[str, Any]:
    """
    Seed content types (field sets) for an ecosystem.

    A content type turns a generic entity into a typed one — a ``release`` post,
    a ``product`` post — by grouping fields that apply only when a discriminator
    field on the record matches. Creates a CustomFieldSet plus the set's fields
    (tagged with field_set_key).

    Example content_types from ecosystem.yaml:
        content_types:
          social_post:
            - key: release
              label: "Release Notes"
              discriminator_field: kind     # optional, default "kind"
              discriminator_value: release  # optional, default = key
              config:                        # optional, inert until higher layers
                view: release-card
              fields:
                - {name: version, type: text}
                - {name: channel, type: select, options: [stable, beta]}
    """
    result = {
        "ecosystem_id": ecosystem.id,
        "ecosystem_slug": ecosystem.slug,
        "sets_created": 0,
        "sets_updated": 0,
        "fields_created": 0,
        "fields_updated": 0,
        "errors": [],
    }

    for entity_type, type_configs in content_types_config.items():
        if not isinstance(type_configs, list):
            continue

        for type_config in type_configs:
            set_key = type_config.get("key")
            if not set_key:
                result["errors"].append({"entity_type": entity_type, "error": "content type 'key' is required"})
                continue

            try:
                _seed_field_set(db, ecosystem.id, entity_type, type_config, result)
            except Exception as e:
                logger.error(f"Error seeding content type {set_key} for {ecosystem.slug}: {e}")
                result["errors"].append({
                    "entity_type": entity_type,
                    "content_type": set_key,
                    "error": str(e),
                })

    db.commit()
    logger.info(
        f"Content-type seeding for {ecosystem.slug}: "
        f"{result['sets_created']} sets created, {result['sets_updated']} updated, "
        f"{result['fields_created']} set-fields created, {len(result['errors'])} errors"
    )
    return result


def _seed_field_set(
    db: Session,
    ecosystem_id: int,
    entity_type: str,
    config: Dict[str, Any],
    result: Dict[str, Any],
) -> None:
    """Upsert one content type (CustomFieldSet) and its tagged field definitions."""
    set_key = config["key"]
    label = config.get("label", set_key.replace("_", " ").title())

    attrs = {
        "label": label,
        "description": config.get("description"),
        "discriminator_field": config.get("discriminator_field", "kind"),
        "discriminator_value": str(config.get("discriminator_value", set_key)),
        "config": config.get("config") or {},
        "sort_order": config.get("sort_order", 0),
        "is_active": config.get("active", True),
    }

    existing = db.query(CustomFieldSet).filter(
        CustomFieldSet.ecosystem_id == ecosystem_id,
        CustomFieldSet.entity_type == entity_type,
        CustomFieldSet.set_key == set_key,
    ).first()

    if existing:
        for key, value in attrs.items():
            setattr(existing, key, value)
        result["sets_updated"] += 1
    else:
        db.add(CustomFieldSet(
            ecosystem_id=ecosystem_id,
            entity_type=entity_type,
            set_key=set_key,
            **attrs,
        ))
        result["sets_created"] += 1

    # Seed the set's fields, each tagged with this set_key.
    for field_config in config.get("fields", []) or []:
        field_result = {"fields_created": 0, "fields_updated": 0, "errors": []}
        _seed_field_definition(
            db, ecosystem_id, entity_type, field_config, field_result, field_set_key=set_key
        )
        result["fields_created"] += field_result["fields_created"]
        result["fields_updated"] += field_result["fields_updated"]
        result["errors"].extend(field_result["errors"])


def seed_all_custom_field_definitions(db: Session) -> Dict[str, Any]:
    """
    Seed custom field definitions for all active ecosystems from their YAML files.

    This is called during the seeding process after ecosystems are created.
    """
    results = []
    ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()  # noqa: E712

    for ecosystem in ecosystems:
        try:
            # Load ecosystem config
            config = _load_ecosystem_config(ecosystem.slug)
            if not config:
                continue

            # Base + set-tagged fields from the custom_fields block.
            custom_fields_config = config.get("custom_fields")
            if custom_fields_config:
                results.append(seed_custom_field_definitions(
                    db, ecosystem, custom_fields_config,
                ))

            # Content types (field sets) from the content_types block.
            content_types_config = config.get("content_types")
            if content_types_config:
                results.append(seed_content_types(
                    db, ecosystem, content_types_config,
                ))

        except Exception as e:
            logger.error(f"Error loading custom fields for {ecosystem.slug}: {e}")
            results.append({
                "ecosystem_slug": ecosystem.slug,
                "error": str(e),
            })

    # Count totals
    total_created = sum(r.get("fields_created", 0) for r in results)
    total_updated = sum(r.get("fields_updated", 0) for r in results)
    total_sets = sum(r.get("sets_created", 0) for r in results)
    total_errors = sum(len(r.get("errors", [])) for r in results)

    return {
        "total_ecosystems": len(ecosystems),
        "ecosystems_with_fields": len([r for r in results if r.get("fields_created", 0) > 0 or r.get("fields_updated", 0) > 0]),
        "total_created": total_created,
        "total_updated": total_updated,
        "total_sets_created": total_sets,
        "total_errors": total_errors,
        "results": results,
    }
