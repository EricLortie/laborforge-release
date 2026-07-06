"""
Skill Bundle Seeding

Seeds ``SkillBundle`` + ``SkillBundleMember`` rows from per-ecosystem
package directories under ``imports/packages/platform/ecosystems/<slug>/skill_bundles/``.

Mirrors the shape of ``seed_skills.py``: a top-level ``index.json`` lists
the bundles, each pointed at its YAML config file. Idempotent — re-running
upserts by ``(ecosystem_id, slug)``.

Run after ``seed_skills`` (members reference Skill rows by slug).
"""
from __future__ import annotations

import json
import logging
import yaml
from pathlib import Path
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from modules.models import Ecosystem, Skill, SkillBundle, SkillBundleMember
from modules.constants import ADMIN_ECOSYSTEM_ID

logger = logging.getLogger(__name__)


PACKAGE_ROOT = Path("imports/packages/platform/ecosystems")
BUNDLES_DIRNAME = "skill_bundles"


def _load_bundle_definitions(ecosystem_dir: Path) -> List[Dict[str, Any]]:
    """Load all bundle YAMLs from one ecosystem's skill_bundles/ directory."""
    bundles_dir = ecosystem_dir / BUNDLES_DIRNAME
    if not bundles_dir.exists() or not bundles_dir.is_dir():
        return []

    index_path = bundles_dir / "index.json"
    entries: List[Dict[str, Any]] = []
    if index_path.exists():
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                idx = json.load(f) or {}
            entries = idx.get("bundles", []) or []
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to parse %s: %s", index_path, e)

    if not entries:
        # Directory-scan fallback for ecosystems without an index.json
        for child in sorted(bundles_dir.iterdir()):
            if child.suffix.lower() in (".yaml", ".yml") and not child.name.startswith("_"):
                entries.append({"slug": child.stem, "config_file": child.name})

    bundles: List[Dict[str, Any]] = []
    for entry in entries:
        cfg_file = entry.get("config_file") or f"{entry.get('slug')}.yaml"
        cfg_path = bundles_dir / cfg_file
        if not cfg_path.exists():
            logger.warning("Bundle config missing: %s", cfg_path)
            continue
        try:
            with open(cfg_path, "r", encoding="utf-8") as f:
                cfg = yaml.safe_load(f) or {}
            cfg["_source_path"] = str(cfg_path)
            bundles.append(cfg)
        except Exception as e:  # noqa: BLE001
            logger.warning("Failed to load bundle %s: %s", cfg_path, e)
    return bundles


def _upsert_bundle(
    db: Session,
    *,
    ecosystem: Ecosystem,
    cfg: Dict[str, Any],
) -> Optional[SkillBundle]:
    """Upsert a single bundle row. Returns the persisted row or None on skip."""
    slug = cfg.get("slug")
    if not slug:
        logger.warning("Bundle config missing slug: %s", cfg.get("_source_path"))
        return None

    bundle = (
        db.query(SkillBundle)
        .filter(
            SkillBundle.ecosystem_id == ecosystem.id,
            SkillBundle.slug == slug,
        )
        .first()
    )
    payload = {
        "name": cfg.get("name") or slug,
        "description": cfg.get("description"),
        "category": cfg.get("category"),
        "visibility": cfg.get("visibility") or "ecosystem",
        "is_system": bool(cfg.get("is_system", False)),
        "is_active": bool(cfg.get("is_active", True)),
        "is_published": bool(cfg.get("is_published", False)),
        "listed": bool(cfg.get("listed", True)),
        "featured": bool(cfg.get("featured", False)),
        "verified": bool(cfg.get("verified", False)),
        "version": cfg.get("version") or "1.0.0",
        "author": cfg.get("author"),
        "tags": cfg.get("tags") or [],
        "icon": cfg.get("icon"),
    }
    if bundle is None:
        bundle = SkillBundle(
            ecosystem_id=ecosystem.id,
            slug=slug,
            **payload,
        )
        db.add(bundle)
    else:
        for k, v in payload.items():
            setattr(bundle, k, v)
    db.flush()
    return bundle


def _sync_members(
    db: Session,
    *,
    ecosystem: Ecosystem,
    bundle: SkillBundle,
    members_cfg: List[Dict[str, Any]],
) -> Dict[str, int]:
    """Resolve member skill slugs and upsert SkillBundleMember rows.

    Skill resolution uses the same cascade as ``SkillService.resolve_skill``:
    ecosystem-specific → admin/system → public. Missing members are logged
    but don't fail the whole bundle.
    """
    added = 0
    updated = 0
    missing: List[str] = []

    # Wipe and re-seed for simplicity — bundles are small and membership
    # changes should be authoritative on each seed run.
    db.query(SkillBundleMember).filter(SkillBundleMember.bundle_id == bundle.id).delete()
    db.flush()

    for entry in members_cfg or []:
        skill_slug = entry.get("skill_slug")
        if not skill_slug:
            continue

        skill = (
            db.query(Skill)
            .filter(Skill.slug == skill_slug, Skill.ecosystem_id == ecosystem.id)
            .first()
        )
        if skill is None:
            skill = (
                db.query(Skill)
                .filter(
                    Skill.slug == skill_slug,
                    Skill.ecosystem_id == ADMIN_ECOSYSTEM_ID,
                    Skill.visibility == "system",
                )
                .first()
            )
        if skill is None:
            skill = (
                db.query(Skill)
                .filter(Skill.slug == skill_slug, Skill.visibility == "public")
                .first()
            )
        if skill is None:
            missing.append(skill_slug)
            continue

        member = SkillBundleMember(
            bundle_id=bundle.id,
            skill_id=skill.id,
            ordinal=int(entry.get("ordinal") or 0),
            role=entry.get("role"),
            required=bool(entry.get("required", True)),
            notes=entry.get("notes"),
        )
        db.add(member)
        added += 1

    db.flush()
    if missing:
        logger.warning(
            "Bundle %s: %d members skipped (skill not found): %s",
            bundle.slug,
            len(missing),
            ", ".join(missing),
        )
    return {"added": added, "updated": updated, "missing": len(missing)}


def seed_skill_bundles(db: Session) -> Dict[str, Any]:
    """
    Seed/refresh skill bundles across all packaged ecosystems.

    Idempotent: upserts by (ecosystem_id, slug) and replaces member rows.
    Returns counts useful for the seeding pipeline's summary log.
    """
    if not PACKAGE_ROOT.exists():
        logger.warning("Package root %s missing; skill_bundles seed skipped", PACKAGE_ROOT)
        return {"bundles": 0, "members": 0, "ecosystems_scanned": 0}

    total_bundles = 0
    total_members = 0
    ecos_scanned = 0

    for eco_dir in sorted(PACKAGE_ROOT.iterdir()):
        if not eco_dir.is_dir():
            continue
        ecosystem = (
            db.query(Ecosystem)
            .filter(Ecosystem.slug == eco_dir.name)
            .first()
        )
        if ecosystem is None:
            continue

        bundles_cfg = _load_bundle_definitions(eco_dir)
        if not bundles_cfg:
            continue
        ecos_scanned += 1

        for cfg in bundles_cfg:
            bundle = _upsert_bundle(db, ecosystem=ecosystem, cfg=cfg)
            if bundle is None:
                continue
            stats = _sync_members(
                db,
                ecosystem=ecosystem,
                bundle=bundle,
                members_cfg=cfg.get("members") or [],
            )
            total_bundles += 1
            total_members += stats["added"]

    db.commit()
    logger.info(
        "seed_skill_bundles: %d bundles, %d members across %d ecosystems",
        total_bundles,
        total_members,
        ecos_scanned,
    )
    return {
        "bundles": total_bundles,
        "members": total_members,
        "ecosystems_scanned": ecos_scanned,
    }
