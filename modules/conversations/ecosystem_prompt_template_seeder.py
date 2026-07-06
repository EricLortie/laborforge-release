"""
Ecosystem Prompt Template Seeder

Reads per-ecosystem `prompt_templates.yaml` files and upserts rows into
SystemPromptTemplate, keyed on (template_key, ecosystem_id). These override
the admin/system default templates for that ecosystem, so e.g. the autonomy
moment prompt resolves to an ecosystem-specific Observe-Reason-Act-Learn
framing rather than the generic fallback.

Resolution order (see CascadingConfigManager.get_system_prompt_template):
  1. (template_key, ecosystem_id=THIS_ECOSYSTEM)  ← seeded by this module
  2. (template_key, ecosystem_id=ADMIN_ECOSYSTEM_ID)
  3. Hardcoded fallback in the calling module

YAML format (example: imports/packages/platform/ecosystems/social/prompt_templates.yaml):

    - template_key: autonomy.moment
      name: "The Lofts — Autonomy Moment"
      description: "Presence-in-the-loop framing for Lofts agents."
      content: |
        ...full prompt text...

    - template_key: autonomy.moment_followup
      name: "The Lofts — Autonomy Followup"
      content: |
        ...{task_prompt}... etc

Idempotent: re-running updates content in place.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List

import yaml
from sqlalchemy.orm import Session

from modules.models import Ecosystem, SystemPromptTemplate
from modules.utils.text_normalization import normalize_yaml_prose

logger = logging.getLogger(__name__)


def _template_type_for_key(template_key: str) -> str:
    """Map template_key prefixes to the template_type taxonomy column."""
    prefix = template_key.split(".", 1)[0] if template_key else ""
    # Keep to existing known types; autonomy and checkin templates live in the
    # "checkin" family (same subsystem in agent_checkin_templates.py).
    if prefix in {"autonomy", "checkin"}:
        return "checkin"
    if prefix == "analysis":
        return "analysis"
    if prefix == "structured_output":
        return "structured_output"
    return "system_task"


def _load_yaml(file_path: Path) -> List[Dict[str, Any]]:
    if not file_path.exists():
        return []
    try:
        data = yaml.safe_load(file_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise ValueError(f"Invalid YAML in {file_path}: {e}") from e
    if not data:
        return []
    if not isinstance(data, list):
        raise ValueError(f"{file_path} must be a YAML list of template objects")
    return data


def _upsert_template(
    db: Session,
    *,
    ecosystem_id: int,
    template_key: str,
    name: str,
    content: str,
    description: str = "",
    canonical_id: str = "",
) -> str:
    """Upsert a single SystemPromptTemplate row. Returns 'created' or 'updated'.

    Routes through ``SystemPromptTemplateService.upsert_by_key`` so the
    seeded row is bit-identical to one written via the settings UI or
    any future MCP write tool. See
    ``docs/architecture/WRITE_SPINE_CONVERGENCE.md``.
    """
    from modules.services.entity_management import SystemPromptTemplateService

    service = SystemPromptTemplateService(
        db,
        # Seeder owns its own commit boundary; the service must not
        # commit per-row mid-loop.
        auto_commit=False,
        skip_versioning=True,
        skip_lifecycle_hooks=True,
    )
    result = service.upsert_by_key(
        ecosystem_id=ecosystem_id,
        template_key=template_key,
        name=name or template_key,
        content=content,
        template_type=_template_type_for_key(template_key),
        description=description or None,
        fields={
            "canonical_id": canonical_id
            or f"ecosystem/{ecosystem_id}:{template_key}",
            "is_system_template": False,
        },
    )
    if not result.success or result.entity is None:
        raise RuntimeError(
            f"SystemPromptTemplateService.upsert_by_key failed for "
            f"{template_key!r}/eco={ecosystem_id}: {result.error}"
        )
    # The service returns success_created on insert, success_updated on
    # in-place mutation, success_no_change on identical re-run. Map all
    # of those into the seeder's two-state ("created" / "updated")
    # contract -- the seeder caller only cares whether the row exists,
    # not whether the latest call was a true diff.
    return "created" if result.changed_fields is None else "updated"


def seed_ecosystem_prompt_templates(db: Session) -> Dict[str, Any]:
    """
    Scan `imports/packages/platform/ecosystems/*/prompt_templates.yaml` and
    upsert every template into SystemPromptTemplate keyed to the ecosystem.

    Returns a summary dict for the seed log.
    """
    from modules.import_path_resolver import get_ecosystems_path

    imports_ecosystems_root = get_ecosystems_path()
    results: Dict[str, Any] = {
        "templates_created": 0,
        "templates_updated": 0,
        "ecosystems_processed": 0,
        "ecosystems_skipped": 0,
        "errors": [],
    }

    if not imports_ecosystems_root.exists():
        logger.warning(
            "Ecosystem prompt template seeder: ecosystems root not found at %s",
            imports_ecosystems_root,
        )
        return results

    for eco_dir in sorted([p for p in imports_ecosystems_root.iterdir() if p.is_dir()]):
        file_path = eco_dir / "prompt_templates.yaml"
        if not file_path.exists():
            continue

        ecosystem_slug = eco_dir.name
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if not ecosystem:
            results["errors"].append(f"ecosystem '{ecosystem_slug}' not found for prompt templates")
            results["ecosystems_skipped"] += 1
            continue

        try:
            items = _load_yaml(file_path)
        except Exception as e:
            results["errors"].append(f"{ecosystem_slug}: {e}")
            results["ecosystems_skipped"] += 1
            continue

        for item in items:
            if not isinstance(item, dict):
                continue
            template_key = (item.get("template_key") or "").strip()
            content = normalize_yaml_prose(item.get("content")) or ""
            if not template_key or not content:
                continue
            name = (item.get("name") or "").strip()
            description = (item.get("description") or "").strip()
            canonical_id = (item.get("canonical_id") or "").strip()

            try:
                status = _upsert_template(
                    db,
                    ecosystem_id=int(ecosystem.id),
                    template_key=template_key,
                    name=name,
                    content=content,
                    description=description,
                    canonical_id=canonical_id,
                )
                if status == "created":
                    results["templates_created"] += 1
                elif status == "updated":
                    results["templates_updated"] += 1
            except Exception as e:
                results["errors"].append(f"{ecosystem_slug}/{template_key}: {e}")

        results["ecosystems_processed"] += 1

    try:
        db.commit()
    except Exception as e:
        db.rollback()
        logger.exception("Ecosystem prompt templates commit failed: %s", e)
        results["errors"].append(f"commit: {e}")

    logger.info(
        "Ecosystem prompt templates seeded: %d created, %d updated across %d ecosystems",
        results["templates_created"],
        results["templates_updated"],
        results["ecosystems_processed"],
    )
    return results
