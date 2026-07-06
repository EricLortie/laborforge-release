"""
Membership Roles Seeder

Seeds ecosystem membership roles:
1. System roles (platform-wide, inherited by all ecosystems)
2. Ecosystem-specific roles (defined in ecosystem.yaml)

System roles include:
- The 4 base access tiers: owner, admin, member, viewer
- Common cross-ecosystem roles: intern, author, contributor, curator

The authoritative source for system roles is
``imports/packages/platform/system/membership_roles.yaml``.  The
``SYSTEM_ROLES`` constant below is a **fallback only** — used if the YAML
is missing or fails to load so the platform still boots with a sane
baseline.  The regression test
``tests/unit/seeding/test_membership_roles_yaml_loader.py`` pins shape
parity between YAML and the constant; keep them in sync when editing.

Ecosystem-specific roles can be defined in ecosystem.yaml under
``membership_roles:``.
"""

import logging
from typing import Dict, Any, List, Optional
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from modules.membership_roles_config import load_system_membership_roles
from modules.models import EcosystemMembershipRole, Ecosystem

logger = logging.getLogger(__name__)


# System roles - available in all ecosystems
# These are seeded with ecosystem_id=NULL and is_system=True.
#
# ⚠ Fallback only: the authoritative source is
# imports/packages/platform/system/membership_roles.yaml.  This constant is
# used only when that YAML is missing or malformed; see ``seed_system_roles``
# below for the resolution logic.
SYSTEM_ROLES: List[Dict[str, Any]] = [
    # Base access tiers (slug matches access_tier)
    {
        "slug": "owner",
        "display_name": "Owner",
        "description": "Full control over the ecosystem, can delete and transfer ownership",
        "access_tier": "owner",
        "badge_color": "warning",
        "badge_icon": "Star",
        "sort_order": 10,
    },
    {
        "slug": "admin",
        "display_name": "Admin",
        "description": "Administrative privileges, can manage users, agents, and settings",
        "access_tier": "admin",
        "badge_color": "secondary",
        "badge_icon": "AdminPanelSettings",
        "sort_order": 20,
    },
    {
        "slug": "member",
        "display_name": "Member",
        "description": "Standard access, can interact with agents and participate",
        "access_tier": "member",
        "badge_color": "primary",
        "badge_icon": "Person",
        "sort_order": 30,
    },
    {
        "slug": "participant",
        "display_name": "Participant",
        "description": "Limited member access for invited or self-registered participants",
        "access_tier": "member",
        "badge_color": "info",
        "badge_icon": "HowToReg",
        "sort_order": 31,
        "role_config": {
            "can_chat": True,
            "can_join_rooms": True,
            "can_comment": True,
            "can_react": True,
            "can_post": False,
        },
    },
    {
        "slug": "viewer",
        "display_name": "Viewer",
        "description": "Read-only access to public content",
        "access_tier": "viewer",
        "badge_color": "default",
        "badge_icon": "Visibility",
        "sort_order": 40,
    },
    # Common cross-ecosystem roles
    {
        "slug": "intern",
        "display_name": "Intern",
        "description": "Learning and observing role with member-level access",
        "access_tier": "member",
        "badge_color": "info",
        "badge_icon": "School",
        "sort_order": 35,
        "role_config": {
            "learning_mode": True,
            "shadow_enabled": True,
        },
    },
    {
        "slug": "author",
        "display_name": "Author",
        "description": "Content creator with member-level access and publishing capabilities",
        "access_tier": "member",
        "badge_color": "success",
        "badge_icon": "Edit",
        "sort_order": 32,
        "role_config": {
            "can_publish": True,
            "content_creator": True,
        },
    },
    {
        "slug": "contributor",
        "display_name": "Contributor",
        "description": "Active contributor with member-level access",
        "access_tier": "member",
        "badge_color": "primary",
        "badge_icon": "Engineering",
        "sort_order": 33,
        "role_config": {
            "contributor": True,
        },
    },
    {
        "slug": "curator",
        "display_name": "Curator",
        "description": "Content curator with elevated permissions for organizing content",
        "access_tier": "admin",
        "badge_color": "secondary",
        "badge_icon": "Collections",
        "sort_order": 25,
        "role_config": {
            "can_curate": True,
            "content_management": True,
        },
    },
    {
        "slug": "moderator",
        "display_name": "Moderator",
        "description": "Community moderator with admin-level access for content moderation",
        "access_tier": "admin",
        "badge_color": "error",
        "badge_icon": "Shield",
        "sort_order": 22,
        "role_config": {
            "can_moderate": True,
            "can_ban_users": True,
        },
    },
]


def load_ecosystem_yaml(ecosystem_path: Path) -> Optional[Dict[str, Any]]:
    """Load ecosystem.yaml configuration file."""
    yaml_path = ecosystem_path / "ecosystem.yaml"
    if not yaml_path.exists():
        return None
    with open(yaml_path, 'r', encoding='utf-8') as f:
        return yaml.safe_load(f)


def find_ecosystem_directories() -> List[Path]:
    """Find all ecosystem directories with ecosystem.yaml files."""
    ecosystem_paths = [
        Path("imports/packages/platform/ecosystems"),
    ]

    directories = []
    for base_path in ecosystem_paths:
        if not base_path.exists():
            continue
        for eco_dir in base_path.iterdir():
            if eco_dir.is_dir() and (eco_dir / "ecosystem.yaml").exists():
                directories.append(eco_dir)

    return directories


def _resolve_system_roles_source() -> List[Dict[str, Any]]:
    """Return the list of system role definitions, preferring the YAML source.

    Falls back to the hardcoded ``SYSTEM_ROLES`` constant when
    ``imports/packages/platform/system/membership_roles.yaml`` is absent or
    malformed, logging a warning so ops has a signal.  This matches the
    "best-effort load with graceful fallback" pattern used for org roles in
    ``modules/org_seed_config.py``.
    """
    yaml_roles = load_system_membership_roles()
    if yaml_roles is None:
        logger.warning(
            "membership_roles.yaml missing or malformed; seeding from "
            "hardcoded SYSTEM_ROLES fallback. Create "
            "imports/packages/platform/system/membership_roles.yaml to "
            "silence this warning."
        )
        return SYSTEM_ROLES
    return yaml_roles


def seed_system_roles(db: Session, force_update: bool = False) -> Dict[str, Any]:
    """
    Seed system-wide membership roles.

    Loads the role definitions from
    ``imports/packages/platform/system/membership_roles.yaml`` when
    available, falling back to the hardcoded ``SYSTEM_ROLES`` constant when
    the file is missing.

    Args:
        db: Database session
        force_update: If True, update existing roles

    Returns:
        Dict with seeding results
    """
    results = {
        "created": 0,
        "updated": 0,
        "skipped": 0,
    }

    source_roles = _resolve_system_roles_source()
    for role_data in source_roles:
        slug = role_data["slug"]

        # Check if exists
        existing = db.query(EcosystemMembershipRole).filter(
            EcosystemMembershipRole.slug == slug,
            EcosystemMembershipRole.ecosystem_id.is_(None),  # System role
        ).first()

        if existing and not force_update:
            results["skipped"] += 1
            continue

        if existing:
            # Update existing
            existing.display_name = role_data["display_name"]
            existing.description = role_data.get("description")
            existing.access_tier = role_data["access_tier"]
            existing.badge_color = role_data.get("badge_color", "default")
            existing.badge_icon = role_data.get("badge_icon")
            existing.role_config = role_data.get("role_config", {})
            existing.sort_order = role_data.get("sort_order", 100)
            existing.is_system = True
            existing.is_active = True
            results["updated"] += 1
            logger.info(f"Updated system role: {slug}")
        else:
            # Create new
            role = EcosystemMembershipRole(
                slug=slug,
                display_name=role_data["display_name"],
                description=role_data.get("description"),
                access_tier=role_data["access_tier"],
                ecosystem_id=None,  # System role
                badge_color=role_data.get("badge_color", "default"),
                badge_icon=role_data.get("badge_icon"),
                role_config=role_data.get("role_config", {}),
                is_system=True,
                is_active=True,
                sort_order=role_data.get("sort_order", 100),
            )
            db.add(role)
            results["created"] += 1
            logger.info(f"Created system role: {slug}")

    db.commit()
    return results


def seed_ecosystem_roles(db: Session, force_update: bool = False) -> Dict[str, Any]:
    """
    Seed ecosystem-specific membership roles from YAML configuration.

    Ecosystem roles are defined in ecosystem.yaml under 'membership_roles:'

    Args:
        db: Database session
        force_update: If True, update existing roles

    Returns:
        Dict with seeding results
    """
    results = {
        "ecosystems_processed": 0,
        "roles_created": 0,
        "roles_updated": 0,
        "roles_skipped": 0,
        "errors": [],
    }

    eco_dirs = find_ecosystem_directories()

    for eco_dir in eco_dirs:
        config = load_ecosystem_yaml(eco_dir)
        if not config:
            continue

        membership_roles = config.get("membership_roles", [])
        if not membership_roles:
            continue

        ecosystem_slug = config.get("slug")
        if not ecosystem_slug:
            continue

        # Get ecosystem
        ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
        if not ecosystem:
            logger.warning(f"Ecosystem '{ecosystem_slug}' not found, skipping membership roles")
            continue

        results["ecosystems_processed"] += 1
        logger.info(f"Processing membership roles for ecosystem: {ecosystem_slug}")

        for role_data in membership_roles:
            try:
                slug = role_data.get("slug")
                if not slug:
                    results["errors"].append(f"Role missing 'slug' in {ecosystem_slug}")
                    continue

                # Check if exists
                existing = db.query(EcosystemMembershipRole).filter(
                    EcosystemMembershipRole.slug == slug,
                    EcosystemMembershipRole.ecosystem_id == ecosystem.id,
                ).first()

                if existing and not force_update:
                    results["roles_skipped"] += 1
                    continue

                # Determine access tier (default to member)
                access_tier = role_data.get("access_tier", "member")
                if access_tier not in ("owner", "admin", "member", "viewer"):
                    access_tier = "member"

                if existing:
                    existing.display_name = role_data.get("display_name", slug.replace("-", " ").title())
                    existing.description = role_data.get("description")
                    existing.access_tier = access_tier
                    existing.badge_color = role_data.get("badge_color", "default")
                    existing.badge_icon = role_data.get("badge_icon")
                    existing.role_config = role_data.get("role_config", {})
                    existing.sort_order = role_data.get("sort_order", 100)
                    existing.is_active = True
                    results["roles_updated"] += 1
                    logger.info(f"Updated role '{slug}' for {ecosystem_slug}")
                else:
                    role = EcosystemMembershipRole(
                        slug=slug,
                        display_name=role_data.get("display_name", slug.replace("-", " ").title()),
                        description=role_data.get("description"),
                        access_tier=access_tier,
                        ecosystem_id=ecosystem.id,
                        badge_color=role_data.get("badge_color", "default"),
                        badge_icon=role_data.get("badge_icon"),
                        role_config=role_data.get("role_config", {}),
                        is_system=False,
                        is_active=True,
                        sort_order=role_data.get("sort_order", 100),
                    )
                    db.add(role)
                    results["roles_created"] += 1
                    logger.info(f"Created role '{slug}' for {ecosystem_slug}")

            except Exception as e:
                logger.error(f"Error seeding role: {e}")
                results["errors"].append(str(e))
                db.rollback()

    db.commit()
    return results


def seed_membership_roles(db: Session, force_update: bool = False) -> Dict[str, Any]:
    """
    Seed all membership roles (system + ecosystem-specific).

    Args:
        db: Database session
        force_update: If True, update existing roles

    Returns:
        Combined seeding results
    """
    logger.info("=== SEEDING MEMBERSHIP ROLES ===")

    # Seed system roles first
    system_results = seed_system_roles(db, force_update)

    # Seed ecosystem-specific roles
    ecosystem_results = seed_ecosystem_roles(db, force_update)

    results = {
        "system_roles": system_results,
        "ecosystem_roles": ecosystem_results,
    }

    logger.info("=== MEMBERSHIP ROLES SEEDING COMPLETE ===")
    logger.info(f"  System roles: {system_results['created']} created, {system_results['updated']} updated")
    logger.info(f"  Ecosystem roles: {ecosystem_results['roles_created']} created, {ecosystem_results['roles_updated']} updated")

    return results


def get_role_by_slug(
    db: Session,
    slug: str,
    ecosystem_id: Optional[int] = None,
) -> Optional[EcosystemMembershipRole]:
    """
    Get a membership role by slug.

    Looks up ecosystem-specific role first, then falls back to system role.

    Args:
        db: Database session
        slug: Role slug
        ecosystem_id: Optional ecosystem ID for ecosystem-specific lookup

    Returns:
        EcosystemMembershipRole or None
    """
    # Try ecosystem-specific first
    if ecosystem_id:
        role = db.query(EcosystemMembershipRole).filter(
            EcosystemMembershipRole.slug == slug,
            EcosystemMembershipRole.ecosystem_id == ecosystem_id,
            EcosystemMembershipRole.is_active == True,
        ).first()
        if role:
            return role

    # Fall back to system role
    return db.query(EcosystemMembershipRole).filter(
        EcosystemMembershipRole.slug == slug,
        EcosystemMembershipRole.ecosystem_id.is_(None),
        EcosystemMembershipRole.is_active == True,
    ).first()


def get_available_roles(
    db: Session,
    ecosystem_id: Optional[int] = None,
) -> List[EcosystemMembershipRole]:
    """
    Get all available membership roles for an ecosystem.

    Includes both system roles and ecosystem-specific roles.

    Args:
        db: Database session
        ecosystem_id: Optional ecosystem ID

    Returns:
        List of available roles, ordered by sort_order
    """
    # Get system roles
    roles = list(db.query(EcosystemMembershipRole).filter(
        EcosystemMembershipRole.ecosystem_id.is_(None),
        EcosystemMembershipRole.is_active == True,
    ).all())

    # Add ecosystem-specific roles
    if ecosystem_id:
        eco_roles = db.query(EcosystemMembershipRole).filter(
            EcosystemMembershipRole.ecosystem_id == ecosystem_id,
            EcosystemMembershipRole.is_active == True,
        ).all()
        roles.extend(eco_roles)

    # Sort by sort_order, then by slug
    return sorted(roles, key=lambda r: (r.sort_order, r.slug))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        result = seed_membership_roles(db, force_update=True)
        print(f"Seeding result: {result}")
    finally:
        db.close()
