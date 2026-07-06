"""Apply per-tenant MCP server instance overrides from ``ecosystem_tools.yaml``.

Background
----------
``modules.seed_mcp_instances.seed_mcp_instances`` creates the BASE set of
``MCPServerInstance`` rows from the platform-shipped manifests under
``imports/packages/platform/system/mcp_servers/*.yaml``. Those are the
default bindings every ecosystem gets unless overridden.

The package exporter (``EcosystemPackageExporter._write_ecosystem_tools``)
captures per-tenant state on top of that base:

  * Per-tenant ``MCPServerInstance.instance_name`` (so two ecosystems
    can have differently-named instances of the same definition).
  * ``enabled`` / ``status`` overrides set by the operator.
  * ``oauth_status`` -- e.g. ``configured`` vs ``pending`` -- captured
    after the tenant authorized an OAuth flow.
  * ``capability_metadata`` populated by post-discovery curator
    overrides.
  * ``container_name`` -- when a tenant pins a specific container.

This module reads ``ecosystem_tools.yaml`` for each known ecosystem and
applies those overrides through ``MCPInstanceService`` (so the
caller-context tenant scope guard and other write-spine semantics fire
just like a REST/MCP write would).

Idempotent: re-running with the same YAML is a no-op when nothing has
changed (the service returns ``EntityResult.success_no_change`` for
diff-free updates).

Closes audit gap R3: prior to this module, ``ecosystem_tools.yaml`` was
written by the exporter but no code read it on import -- per-tenant MCP
binding state silently reverted to the platform defaults on every
round-trip / reset+seed cycle.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

import yaml

from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


# Per-instance fields the override layer is allowed to touch. Aligns
# with ``EcosystemPackageExporter.build_ecosystem_tool_yaml``: anything
# the exporter writes, the importer may apply.
_OVERRIDE_FIELDS = (
    "instance_name",
    "enabled",
    "status",
    "scope",
    "container_name",
    "oauth_status",
    "capability_metadata",
)


def _find_ecosystem_tools_files(config_dir: Path) -> List[Path]:
    """Locate every ``ecosystem_tools.yaml`` under the bundle.

    Walks ``config_dir/packages/platform/ecosystems/*/ecosystem_tools.yaml``.
    Returns sorted paths so behaviour is stable across runs.
    """
    base = config_dir / "packages" / "platform" / "ecosystems"
    if not base.exists():
        return []
    found = sorted(base.glob("*/ecosystem_tools.yaml"))
    return list(found)


def _load_overrides(yaml_path: Path) -> List[Dict[str, Any]]:
    """Parse a single ecosystem_tools.yaml. Returns [] on any error."""
    try:
        data = yaml.safe_load(yaml_path.read_text(encoding="utf-8")) or {}
    except Exception as exc:
        logger.warning("Failed to parse %s: %s", yaml_path, exc)
        return []
    instances = data.get("instances")
    if not isinstance(instances, list):
        return []
    return [i for i in instances if isinstance(i, dict)]


def _resolve_ecosystem(db: Session, slug: str):
    """Resolve a slug to an Ecosystem row. Returns None if missing."""
    from modules.models import Ecosystem
    return db.query(Ecosystem).filter(Ecosystem.slug == slug).first()


def _resolve_definition_id(db: Session, definition_name: str) -> Optional[int]:
    """Resolve a definition name to its current id."""
    from modules.models import MCPServerDefinition
    row = (
        db.query(MCPServerDefinition)
        .filter(MCPServerDefinition.name == definition_name)
        .first()
    )
    return int(row.id) if row else None


def _find_existing_instance(
    db: Session,
    *,
    definition_id: int,
    ecosystem_id: int,
):
    """Find the existing per-tenant instance for (definition, ecosystem)."""
    from modules.models import MCPServerInstance
    return (
        db.query(MCPServerInstance)
        .filter(
            MCPServerInstance.definition_id == definition_id,
            MCPServerInstance.ecosystem_id == ecosystem_id,
        )
        .first()
    )


def apply_ecosystem_tools_overrides(
    db: Session,
    config_dir: Path,
    *,
    ecosystem_slugs: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    """Apply per-tenant MCP instance overrides from the bundle.

    Args:
        db: SQLAlchemy session. The caller owns it; this function
            commits via the service layer's ``auto_commit=True``.
        config_dir: Bundle / imports root. The seeder shape:
            ``<config_dir>/packages/platform/ecosystems/<slug>/ecosystem_tools.yaml``.
        ecosystem_slugs: When provided, restrict to these slugs (the
            round-trip importer passes the single bundle slug). When
            None, applies every file found -- the reset+seed shape.

    Returns:
        Summary dict: ``{"applied": N, "skipped": M, "warnings": [...]}``
    """
    from modules.services.entity_management import MCPInstanceService

    summary: Dict[str, Any] = {
        "files_processed": 0,
        "instances_applied": 0,
        "instances_skipped": 0,
        "warnings": [],
    }

    files = _find_ecosystem_tools_files(config_dir)
    if not files:
        logger.debug("No ecosystem_tools.yaml files in %s", config_dir)
        return summary

    allowed_slugs = set(ecosystem_slugs) if ecosystem_slugs else None

    for yaml_path in files:
        slug = yaml_path.parent.name
        if allowed_slugs is not None and slug not in allowed_slugs:
            continue

        ecosystem = _resolve_ecosystem(db, slug)
        if ecosystem is None:
            summary["warnings"].append(
                f"ecosystem_tools.yaml for unknown slug '{slug}'; skipped"
            )
            continue

        overrides = _load_overrides(yaml_path)
        if not overrides:
            continue

        summary["files_processed"] += 1
        service = MCPInstanceService(db=db, auto_commit=True)

        for entry in overrides:
            definition_name = entry.get("definition_name")
            if not definition_name:
                summary["instances_skipped"] += 1
                continue

            definition_id = _resolve_definition_id(db, definition_name)
            if definition_id is None:
                summary["warnings"].append(
                    f"ecosystem={slug} definition_name={definition_name!r} "
                    f"-- no matching MCPServerDefinition; skipped (the "
                    f"target stack may not ship that server)"
                )
                summary["instances_skipped"] += 1
                continue

            existing = _find_existing_instance(
                db,
                definition_id=definition_id,
                ecosystem_id=int(ecosystem.id),
            )

            # Project the YAML entry onto the service's update payload.
            updates: Dict[str, Any] = {}
            for field in _OVERRIDE_FIELDS:
                if field in entry and entry[field] is not None:
                    updates[field] = entry[field]

            if not updates:
                summary["instances_skipped"] += 1
                continue

            if existing is None:
                # No base row exists -- create through the service so
                # the row picks up the tenant-scope guard etc.
                instance_name = updates.pop("instance_name", None) or (
                    f"mcp-{definition_name}-eco-{ecosystem.id}"
                )
                result = service.upsert_by_instance_name(
                    instance_name=instance_name,
                    definition_id=definition_id,
                    ecosystem_id=int(ecosystem.id),
                    fields=updates,
                )
            else:
                # Apply overrides on top of the base.
                result = service.update(
                    instance_id=int(existing.id),
                    updates=updates,
                )

            if not result.success:
                summary["warnings"].append(
                    f"ecosystem={slug} definition={definition_name}: "
                    f"override apply failed: {result.error}"
                )
                summary["instances_skipped"] += 1
                continue

            if result.created or result.updated:
                summary["instances_applied"] += 1
            else:
                summary["instances_skipped"] += 1

    logger.info(
        "ecosystem_tools overrides: %s files, %s applied, %s skipped",
        summary["files_processed"],
        summary["instances_applied"],
        summary["instances_skipped"],
    )
    return summary


__all__ = ["apply_ecosystem_tools_overrides"]
