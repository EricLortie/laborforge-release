"""Seed governance profiles — AEP autonomy postures + residency policies.

The "spectrum is pure policy" seeding leg
(``docs/architecture/AGENTIAL_AUTONOMY_GATING_SPINE.md`` §0, Phase 2): a
sovereign-government tenant and a fully-autonomous tenant run on the same
platform, same code, different YAML. This module makes both postures
seedable:

1. ``seed_data_residency_policies(db)`` — upserts named
   ``DataResidencyPolicy`` rows from
   ``imports/packages/platform/system/data_residency_policies.yaml``
   (idempotent by ``policy_name``).
2. ``apply_governance_profiles(db)`` — scans every seeded ecosystem
   package's ``ecosystem.yaml`` for a ``governance:`` block:

       governance:
         oversight_profile: sovereign
         data_residency_policy: canadian-sovereign

   * ``oversight_profile`` merges the named profile from
     ``oversight_profiles.yaml`` into ``ecosystem.settings["oversight"]``
     as a BASE — keys the ecosystem already carries win, so a tenant can
     adopt a profile and still fine-tune. The write goes through
     ``EcosystemService`` (Ecosystem is an analyzer-watched entity).
   * ``data_residency_policy`` upserts the tenant's
     ``EcosystemDataResidencyConfig`` row (unique per ecosystem; direct
     ORM is the seeder-path convention for these unwatched config rows).

Both steps are idempotent and non-fatal per-item: a bad profile name or a
missing ecosystem logs a warning and is reported in the summary instead
of failing the seed. Called from the yaml_seeder flow after ecosystems
exist (step 4.5.5).
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from sqlalchemy.orm import Session

from modules.import_path_resolver import get_system_file

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# YAML loaders (uncached — seeding is not a hot path; always read fresh)
# ---------------------------------------------------------------------------


def load_oversight_profiles() -> Dict[str, Dict[str, Any]]:
    """``profiles`` map from oversight_profiles.yaml (name -> profile)."""
    return _load_named_map("oversight_profiles.yaml", "profiles")


def load_data_residency_policies() -> Dict[str, Dict[str, Any]]:
    """``policies`` map from data_residency_policies.yaml (name -> policy)."""
    return _load_named_map("data_residency_policies.yaml", "policies")


def _load_named_map(filename: str, key: str) -> Dict[str, Dict[str, Any]]:
    try:
        path = get_system_file(filename)
        with open(path, "r", encoding="utf-8") as fp:
            doc = yaml.safe_load(fp) or {}
        entries = doc.get(key) or {}
        if not isinstance(entries, dict):
            logger.error("%s: %r is not a map; ignoring", filename, key)
            return {}
        return {str(name): dict(value or {}) for name, value in entries.items()}
    except FileNotFoundError:
        logger.warning("%s not found at platform/system; nothing to seed", filename)
        return {}
    except Exception as exc:
        logger.error("Failed to load %s: %s", filename, exc)
        return {}


# ---------------------------------------------------------------------------
# Residency policy rows
# ---------------------------------------------------------------------------


def seed_data_residency_policies(db: Session) -> Dict[str, Any]:
    """Upsert DataResidencyPolicy rows by policy_name. Idempotent."""
    from modules.models import DataResidencyPolicy

    policies = load_data_residency_policies()
    created, updated, errors = 0, 0, []
    for name, spec in policies.items():
        try:
            row = (
                db.query(DataResidencyPolicy)
                .filter(DataResidencyPolicy.policy_name == name)
                .first()
            )
            values = {
                "display_name": spec.get("display_name") or name,
                "description": spec.get("description"),
                "policy_type": spec.get("policy_type") or "region_pin",
                "default_strategy": spec.get("default_strategy") or "reject_cross_region",
                "strategy_config": dict(spec.get("strategy_config") or {}),
                "is_system_default": bool(spec.get("is_system_default", False)),
                "is_active": bool(spec.get("is_active", True)),
            }
            if row is None:
                row = DataResidencyPolicy(policy_name=name, **values)
                db.add(row)
                created += 1
            else:
                for field, value in values.items():
                    setattr(row, field, value)
                updated += 1
        except Exception as exc:
            logger.warning("Failed to seed residency policy %r: %s", name, exc)
            errors.append({"policy": name, "error": str(exc)})
    db.commit()
    logger.info(
        "Residency policies seeded: %d created, %d updated, %d errors",
        created, updated, len(errors),
    )
    return {"created": created, "updated": updated, "errors": errors}


# ---------------------------------------------------------------------------
# Per-ecosystem governance application
# ---------------------------------------------------------------------------


def apply_governance_profiles(db: Session) -> Dict[str, Any]:
    """Apply ``governance:`` blocks from seeded ecosystem.yaml files."""
    profiles = load_oversight_profiles()
    applied_oversight, applied_residency, skipped, errors = 0, 0, [], []

    for eco_yaml in _find_ecosystem_yamls():
        try:
            with open(eco_yaml, "r", encoding="utf-8") as fp:
                doc = yaml.safe_load(fp) or {}
        except Exception as exc:
            errors.append({"file": str(eco_yaml), "error": f"unreadable: {exc}"})
            continue

        governance = doc.get("governance")
        if not isinstance(governance, dict) or not governance:
            continue
        slug = str(doc.get("slug") or "").strip()
        if not slug:
            errors.append({"file": str(eco_yaml), "error": "governance block but no slug"})
            continue

        from modules.models import Ecosystem

        eco = db.query(Ecosystem).filter(Ecosystem.slug == slug).first()
        if eco is None:
            skipped.append({"slug": slug, "reason": "ecosystem not seeded"})
            continue

        profile_name = str(governance.get("oversight_profile") or "").strip()
        if profile_name:
            ok, err = _apply_oversight_profile(db, eco, profile_name, profiles)
            if ok:
                applied_oversight += 1
            elif err:
                errors.append({"slug": slug, "error": err})

        policy_name = str(governance.get("data_residency_policy") or "").strip()
        if policy_name:
            ok, err = _attach_residency_policy(db, eco.id, policy_name)
            if ok:
                applied_residency += 1
            elif err:
                errors.append({"slug": slug, "error": err})

    logger.info(
        "Governance profiles applied: %d oversight, %d residency, "
        "%d skipped, %d errors",
        applied_oversight, applied_residency, len(skipped), len(errors),
    )
    return {
        "oversight_applied": applied_oversight,
        "residency_applied": applied_residency,
        "skipped": skipped,
        "errors": errors,
    }


def _apply_oversight_profile(
    db: Session, eco: Any, profile_name: str, profiles: Dict[str, Dict[str, Any]]
) -> tuple:
    """Merge the named profile under settings["oversight"] (profile is BASE,
    the ecosystem's existing oversight keys win). Routed through
    EcosystemService — Ecosystem is an analyzer-watched entity."""
    profile = profiles.get(profile_name)
    if profile is None:
        return False, (
            f"unknown oversight_profile '{profile_name}' "
            f"(known: {sorted(profiles)})"
        )
    overlay = profile.get("oversight")
    if not isinstance(overlay, dict) or not overlay:
        return False, f"profile '{profile_name}' carries no oversight block"

    from modules.services.entity_management import EcosystemService, deep_merge_dicts

    existing_settings = dict(eco.settings or {})
    existing_oversight = existing_settings.get("oversight")
    merged = deep_merge_dicts(
        dict(overlay),
        existing_oversight if isinstance(existing_oversight, dict) else {},
    )
    new_settings = {**existing_settings, "oversight": merged}

    service = EcosystemService(
        db, skip_versioning=True, skip_lifecycle_hooks=True, auto_commit=True,
    )
    result = service.update(eco.id, settings=new_settings)
    if not result.success:
        return False, f"settings update failed: {result.error}"
    logger.info(
        "Applied oversight profile '%s' to ecosystem '%s'",
        profile_name, eco.slug,
    )
    return True, None


def _attach_residency_policy(
    db: Session, ecosystem_id: int, policy_name: str
) -> tuple:
    """Upsert the tenant's EcosystemDataResidencyConfig (unique per eco)."""
    from modules.models import DataResidencyPolicy, EcosystemDataResidencyConfig

    policy = (
        db.query(DataResidencyPolicy)
        .filter(
            DataResidencyPolicy.policy_name == policy_name,
            DataResidencyPolicy.is_active == True,  # noqa: E712
        )
        .first()
    )
    if policy is None:
        return False, (
            f"unknown/inactive data_residency_policy '{policy_name}' — "
            f"is data_residency_policies.yaml seeded?"
        )

    row = (
        db.query(EcosystemDataResidencyConfig)
        .filter(EcosystemDataResidencyConfig.ecosystem_id == ecosystem_id)
        .first()
    )
    if row is None:
        row = EcosystemDataResidencyConfig(
            ecosystem_id=ecosystem_id,
            data_residency_policy_id=policy.id,
        )
        db.add(row)
    else:
        row.data_residency_policy_id = policy.id
    db.commit()
    logger.info(
        "Attached residency policy '%s' to ecosystem %d",
        policy_name, ecosystem_id,
    )
    return True, None


def _find_ecosystem_yamls() -> List[Path]:
    """Every ecosystem.yaml under the platform + standalone ecosystem packages."""
    try:
        # get_system_file returns a CWD-usable path to platform/system/<file>;
        # the packages root is two levels up from system/.
        system_dir = Path(get_system_file("oversight_profiles.yaml")).parent
        packages_root = system_dir.parent.parent  # imports/packages
    except Exception as exc:
        logger.error("Cannot locate imports packages root: %s", exc)
        return []

    found: List[Path] = []
    for pattern in (
        "platform/ecosystems/*/ecosystem.yaml",
        "ecosystems/*/ecosystem.yaml",
    ):
        found.extend(sorted(packages_root.glob(pattern)))
    return found


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def seed_governance(db: Session) -> Dict[str, Any]:
    """Seed residency policies, then apply per-ecosystem governance blocks."""
    return {
        "residency_policies": seed_data_residency_policies(db),
        "profiles": apply_governance_profiles(db),
    }


__all__ = [
    "apply_governance_profiles",
    "load_data_residency_policies",
    "load_oversight_profiles",
    "seed_data_residency_policies",
    "seed_governance",
]
