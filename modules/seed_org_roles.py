"""
Organizational Roles Seeder

Seeds organizational roles, routing rules, and role assignments from YAML configuration.
Part of the platform bootstrap process.
"""

import logging
from typing import Dict, Any, List, Optional
from sqlalchemy.orm import Session

from modules.models import (
    OrgRole,
    OrgRoleInstall,
    OrgRoleAssignment,
    OrgRoutingRule,
    OrgDelegation,
    EcosystemFrontendSlot,
    Ecosystem,
    Agent,
    Team,
    User,
    UserEcosystemMembership,
)
from modules.org_seed_config import load_org_roles_config
from modules.seed_reference_validation import (
    _normalize_slug,
    validate_org_role_seed_references,
)

logger = logging.getLogger(__name__)


def _scope_org_config_to_seeded_ecosystems(
    config: Dict[str, Any],
    known_ecosystems: set,
) -> tuple:
    """Drop org-chart entries that target ecosystems absent from this seed.

    org_roles.yaml describes the FULL platform org chart, but filtered seed
    contracts (oss_minimal, SEED_ECOSYSTEM_SLUGS subsets) seed only some
    ecosystems. Entries pointing at absent ecosystems are out of scope for
    the deployment, not reference errors — validating them against the DB
    hard-fails the whole org_roles section (and, downstream, every
    user_affiliations org_role_assignment, because no role definitions get
    seeded). Role DEFINITIONS are always kept: they are platform-global and
    affiliations inside seeded ecosystems depend on them (the admin
    users.yaml assigns org role 'admin').

    Returns (scoped_config, skipped_counts, scoped_out_ecosystem_slugs).
    Entries with a MISSING ecosystem_slug are kept so the strict validator
    still reports them exactly as before.
    """
    skipped = {
        "seed_assignments": 0,
        "ecosystem_routing_rules": 0,
        "seed_delegations": 0,
        "seed_frontend_slots": 0,
    }
    scoped_out: set = set()

    def _keep(*slugs: Any) -> bool:
        ok = True
        for raw in slugs:
            slug = _normalize_slug(raw)
            if slug and slug not in known_ecosystems:
                scoped_out.add(slug)
                ok = False
        return ok

    scoped = dict(config)

    scoped_roles = []
    for role_config in config.get("roles", []) or []:
        role_config = dict(role_config)
        kept_assignments = []
        for assignment in role_config.get("seed_assignments", []) or []:
            target = _normalize_slug(assignment.get("ecosystem_slug"))
            agent_eco = _normalize_slug(assignment.get("agent_ecosystem_slug")) or target
            if _keep(target, agent_eco):
                kept_assignments.append(assignment)
            else:
                skipped["seed_assignments"] += 1
        role_config["seed_assignments"] = kept_assignments
        scoped_roles.append(role_config)
    scoped["roles"] = scoped_roles

    scoped["ecosystem_routing_rules"] = []
    for rule in config.get("ecosystem_routing_rules", []) or []:
        if _keep(rule.get("ecosystem_slug")):
            scoped["ecosystem_routing_rules"].append(rule)
        else:
            skipped["ecosystem_routing_rules"] += 1

    scoped["seed_delegations"] = []
    for delegation in config.get("seed_delegations", []) or []:
        eco = _normalize_slug(delegation.get("ecosystem_slug"))
        to_eco = _normalize_slug(delegation.get("to_agent_ecosystem_slug")) or eco
        if _keep(eco, to_eco):
            scoped["seed_delegations"].append(delegation)
        else:
            skipped["seed_delegations"] += 1

    scoped["seed_frontend_slots"] = []
    for slot in config.get("seed_frontend_slots", []) or []:
        if _keep(slot.get("ecosystem_slug")):
            scoped["seed_frontend_slots"].append(slot)
        else:
            skipped["seed_frontend_slots"] += 1

    return scoped, skipped, scoped_out


def seed_org_roles(db: Session, force_update: bool = False) -> Dict[str, Any]:
    """
    Seed organizational roles from YAML configuration.

    Args:
        db: Database session
        force_update: If True, update existing roles even if they exist

    Returns:
        Dict with seeding results
    """
    logger.info("=== SEEDING ORGANIZATIONAL ROLES ===")

    results = {
        "roles_created": 0,
        "roles_updated": 0,
        "roles_skipped": 0,
        "routing_rules_created": 0,
        "routing_rules_updated": 0,
        "assignments_created": 0,
        "errors": [],
    }

    config = load_org_roles_config()
    if not config:
        logger.warning("No org_roles.yaml found, skipping org roles seeding")
        return results

    ecosystem_slugs = [slug for (slug,) in db.query(Ecosystem.slug).all()]
    known_ecosystems = {_normalize_slug(slug) for slug in ecosystem_slugs if _normalize_slug(slug)}
    config, scope_skips, scoped_out = _scope_org_config_to_seeded_ecosystems(config, known_ecosystems)
    if any(scope_skips.values()):
        results["scoped_out"] = dict(scope_skips)
        logger.info(
            "Org seed scoped to %d seeded ecosystem(s); skipped %s targeting absent ecosystems %s "
            "(expected under filtered seed contracts, e.g. oss_minimal)",
            len(known_ecosystems),
            ", ".join(f"{count} {section}" for section, count in scope_skips.items() if count),
            sorted(scoped_out),
        )

    agents_by_ecosystem: Dict[str, set[str]] = {}
    for ecosystem_slug, agent_slug in db.query(Ecosystem.slug, Agent.slug).join(
        Agent,
        Agent.ecosystem_id == Ecosystem.id,
    ).all():
        agents_by_ecosystem.setdefault(ecosystem_slug, set()).add(agent_slug)

    users_by_ecosystem: Dict[str, set[str]] = {}
    for ecosystem_slug, email in (
        db.query(Ecosystem.slug, User.email)
        .join(UserEcosystemMembership, UserEcosystemMembership.ecosystem_id == Ecosystem.id)
        .join(User, User.id == UserEcosystemMembership.user_id)
        .all()
    ):
        users_by_ecosystem.setdefault(ecosystem_slug, set()).add((email or "").strip().lower())

    teams_by_ecosystem: Dict[str, set[str]] = {}
    for ecosystem_slug, team_slug in (
        db.query(Ecosystem.slug, Team.slug)
        .join(Team, Team.ecosystem_id == Ecosystem.id)
        .all()
    ):
        teams_by_ecosystem.setdefault(ecosystem_slug, set()).add(team_slug)

    reference_validation = validate_org_role_seed_references(
        config,
        ecosystem_slugs=ecosystem_slugs,
        agents_by_ecosystem=agents_by_ecosystem,
        users_by_ecosystem=users_by_ecosystem,
        teams_by_ecosystem=teams_by_ecosystem,
    )
    if not reference_validation.is_valid:
        raise ValueError(
            "Org role seed reference validation failed: "
            + "; ".join(reference_validation.errors)
        )

    roles_config = config.get("roles", [])
    routing_rules_config = config.get("routing_rules", [])

    # Get admin ecosystem for system roles
    admin_ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == "admin").first()
    admin_eco_id = admin_ecosystem.id if admin_ecosystem else None

    # ═══════════════════════════════════════════════════════════════
    # SEED ROLES
    # ═══════════════════════════════════════════════════════════════

    for role_config in roles_config:
        try:
            slug = role_config.get("slug")
            if not slug:
                results["errors"].append("Role missing 'slug' field")
                continue

            # Check if role exists
            existing = db.query(OrgRole).filter(OrgRole.slug == slug).first()

            if existing and not force_update:
                results["roles_skipped"] += 1
                logger.debug(f"Role '{slug}' already exists, skipping")
                continue

            # Prepare role data.
            #
            # `applicable_to_ecosystems` (optional, list of ecosystem slugs)
            # is a tenant-applicability filter. When present, the role is
            # only meaningful in those ecosystems:
            #   - Seed-time: `_seed_role_assignment` skips any
            #     `seed_assignment.ecosystem_slug` not in the list,
            #     preventing OrgRoleInstall rows for non-applicable
            #     ecosystems.
            #   - Runtime: `check_role_coverage` filters out warnings
            #     for ecosystems not in the list.
            # We store it under `routing_config` to avoid a schema
            # migration; the seed_role_assignment + coverage-check code
            # paths read it from there.
            routing_config = dict(role_config.get("routing_config") or {})
            applicable_to = role_config.get("applicable_to_ecosystems")
            if applicable_to is not None:
                # Normalize: drop empty strings, dedupe, keep order
                applicable_to = [s for s in dict.fromkeys(applicable_to) if isinstance(s, str) and s.strip()]
                routing_config["applicable_to_ecosystems"] = applicable_to

            role_data = {
                "slug": slug,
                "display_name": role_config.get("display_name", slug.replace("_", " ").title()),
                "description": role_config.get("description"),
                "scope": role_config.get("scope", "ecosystem"),
                "temporal_layer": role_config.get("temporal_layer", "tactical"),
                "category": role_config.get("category"),
                "authority_config": role_config.get("authority_config", {}),
                "routing_config": routing_config,
                "required_jobs": role_config.get("required_jobs", []),
                "visibility": role_config.get("visibility", "ecosystem"),
                "is_system": role_config.get("is_system", False),
                "is_active": True,
                "federated": role_config.get("federated", False),
                "federation_config": role_config.get("federation_config"),
                # Cross-ecosystem support: default agent for auto-fill fallback
                "default_agent_slug": role_config.get("default_agent_slug"),
                # Frontend display configuration
                "frontend_config": role_config.get("frontend_config"),
            }

            # Set owner ecosystem for system roles
            if role_data["is_system"] or role_data["visibility"] == "system":
                role_data["owner_ecosystem_id"] = admin_eco_id

            if existing:
                # Update existing role
                for key, value in role_data.items():
                    if value is not None:
                        setattr(existing, key, value)
                db.commit()
                results["roles_updated"] += 1
                logger.info(f"Updated role: {slug}")
            else:
                # Create new role
                role = OrgRole(**role_data)
                db.add(role)
                db.commit()
                results["roles_created"] += 1
                logger.info(f"Created role: {slug}")

            # Process seed_assignments for this role
            seed_assignments = role_config.get("seed_assignments", [])
            role_obj = db.query(OrgRole).filter(OrgRole.slug == slug).first()

            for assignment_config in seed_assignments:
                try:
                    _seed_role_assignment(db, role_obj, assignment_config, results)
                except Exception as e:
                    logger.warning(f"Failed to create assignment for role '{slug}': {e}")
                    results["errors"].append(f"Assignment for '{slug}': {str(e)}")

        except Exception as e:
            logger.error(f"Error seeding role '{role_config.get('slug', 'unknown')}': {e}")
            results["errors"].append(f"Role '{role_config.get('slug', 'unknown')}': {str(e)}")

    # ═══════════════════════════════════════════════════════════════
    # SEED ROUTING RULES
    # ═══════════════════════════════════════════════════════════════

    for rule_config in routing_rules_config:
        try:
            slug = rule_config.get("slug")
            if not slug:
                results["errors"].append("Routing rule missing 'slug' field")
                continue

            # Check if rule exists
            existing = db.query(OrgRoutingRule).filter(
                OrgRoutingRule.slug == slug,
                OrgRoutingRule.ecosystem_id == None,  # Platform-wide rules
            ).first()

            if existing and not force_update:
                logger.debug(f"Routing rule '{slug}' already exists, skipping")
                continue

            rule_data = {
                "slug": slug,
                "display_name": rule_config.get("display_name", slug.replace("_", " ").title()),
                "description": rule_config.get("description"),
                "match_config": rule_config.get("match_config", {}),
                "target_role_slug": rule_config.get("target_role_slug"),
                "fallback_role_slug": rule_config.get("fallback_role_slug"),
                "routing_behavior": rule_config.get("routing_behavior", {}),
                "priority": rule_config.get("priority", 0),
                "is_active": True,
                "ecosystem_id": None,  # Platform-wide rule
            }

            if existing:
                for key, value in rule_data.items():
                    if value is not None:
                        setattr(existing, key, value)
                db.commit()
                results["routing_rules_updated"] += 1
                logger.info(f"Updated routing rule: {slug}")
            else:
                rule = OrgRoutingRule(**rule_data)
                db.add(rule)
                db.commit()
                results["routing_rules_created"] += 1
                logger.info(f"Created routing rule: {slug}")

        except Exception as e:
            logger.error(f"Error seeding routing rule '{rule_config.get('slug', 'unknown')}': {e}")
            results["errors"].append(f"Routing rule '{rule_config.get('slug', 'unknown')}': {str(e)}")

    # ═══════════════════════════════════════════════════════════════
    # SEED FRONTEND SLOTS
    # ═══════════════════════════════════════════════════════════════

    frontend_slots_config = config.get("seed_frontend_slots", [])
    results["frontend_slots_created"] = 0
    results["frontend_slots_updated"] = 0

    for slot_config in frontend_slots_config:
        try:
            ecosystem_slug = slot_config.get("ecosystem_slug")
            slot_name = slot_config.get("slot_name")

            if not ecosystem_slug or not slot_name:
                results["errors"].append("Frontend slot missing ecosystem_slug or slot_name")
                continue

            # Find ecosystem
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug
            ).first()
            if not ecosystem:
                logger.warning(f"Ecosystem '{ecosystem_slug}' not found for frontend slot")
                continue

            # Check if slot already exists
            existing = db.query(EcosystemFrontendSlot).filter(
                EcosystemFrontendSlot.ecosystem_id == ecosystem.id,
                EcosystemFrontendSlot.slot_name == slot_name,
            ).first()

            slot_data = {
                "ecosystem_id": ecosystem.id,
                "slot_name": slot_name,
                "role_slug": slot_config.get("role_slug"),
                "agent_id": slot_config.get("agent_id"),
                "fallback_to_primary": slot_config.get("fallback_to_primary", True),
                "fallback_agent_id": slot_config.get("fallback_agent_id"),
                "config": slot_config.get("config", {}),
                "is_active": True,
            }

            if existing:
                if force_update:
                    for key, value in slot_data.items():
                        if value is not None:
                            setattr(existing, key, value)
                    db.commit()
                    results["frontend_slots_updated"] += 1
                    logger.debug(f"Updated frontend slot: {ecosystem_slug}/{slot_name}")
            else:
                slot = EcosystemFrontendSlot(**slot_data)
                db.add(slot)
                db.commit()
                results["frontend_slots_created"] += 1
                logger.info(f"Created frontend slot: {ecosystem_slug}/{slot_name}")

        except Exception as e:
            logger.warning(f"Error seeding frontend slot: {e}")
            results["errors"].append(f"Frontend slot: {str(e)}")

    # ═══════════════════════════════════════════════════════════════
    # SEED ECOSYSTEM-SPECIFIC ROUTING RULES
    # ═══════════════════════════════════════════════════════════════

    ecosystem_routing_rules = config.get("ecosystem_routing_rules", [])
    results["ecosystem_routing_rules_created"] = 0

    for rule_config in ecosystem_routing_rules:
        try:
            ecosystem_slug = rule_config.get("ecosystem_slug")
            slug = rule_config.get("slug")

            if not ecosystem_slug or not slug:
                results["errors"].append("Ecosystem routing rule missing ecosystem_slug or slug")
                continue

            # Find ecosystem
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug
            ).first()
            if not ecosystem:
                logger.warning(f"Ecosystem '{ecosystem_slug}' not found for routing rule")
                continue

            # Check if rule exists for this ecosystem
            existing = db.query(OrgRoutingRule).filter(
                OrgRoutingRule.slug == slug,
                OrgRoutingRule.ecosystem_id == ecosystem.id,
            ).first()

            if existing and not force_update:
                logger.debug(f"Ecosystem routing rule '{slug}' already exists for {ecosystem_slug}")
                continue

            rule_data = {
                "slug": slug,
                "display_name": rule_config.get("display_name", slug.replace("_", " ").title()),
                "description": rule_config.get("description"),
                "match_config": rule_config.get("match_config", {}),
                "target_role_slug": rule_config.get("target_role_slug"),
                "fallback_role_slug": rule_config.get("fallback_role_slug"),
                "routing_behavior": rule_config.get("routing_behavior", {}),
                "priority": rule_config.get("priority", 0),
                "is_active": True,
                "ecosystem_id": ecosystem.id,
            }

            if existing:
                for key, value in rule_data.items():
                    if value is not None:
                        setattr(existing, key, value)
                db.commit()
                logger.info(f"Updated ecosystem routing rule: {ecosystem_slug}/{slug}")
            else:
                rule = OrgRoutingRule(**rule_data)
                db.add(rule)
                db.commit()
                results["ecosystem_routing_rules_created"] += 1
                logger.info(f"Created ecosystem routing rule: {ecosystem_slug}/{slug}")

        except Exception as e:
            logger.warning(f"Error seeding ecosystem routing rule: {e}")
            results["errors"].append(f"Ecosystem routing rule: {str(e)}")

    # ═══════════════════════════════════════════════════════════════
    # SEED DELEGATIONS
    # ═══════════════════════════════════════════════════════════════

    seed_delegations = config.get("seed_delegations", [])
    results["delegations_created"] = 0

    for delegation_config in seed_delegations:
        try:
            ecosystem_slug = delegation_config.get("ecosystem_slug")
            from_agent_slug = delegation_config.get("from_agent_slug")
            to_agent_slug = delegation_config.get("to_agent_slug")

            if not ecosystem_slug or not from_agent_slug or not to_agent_slug:
                results["errors"].append("Delegation missing required fields")
                continue

            # Find ecosystem
            ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug == ecosystem_slug
            ).first()
            if not ecosystem:
                logger.warning(f"Ecosystem '{ecosystem_slug}' not found for delegation")
                continue

            # Find from_agent in the ecosystem
            from_agent = db.query(Agent).filter(
                Agent.slug == from_agent_slug,
                Agent.ecosystem_id == ecosystem.id,
            ).first()
            if not from_agent:
                logger.warning(f"From agent '{from_agent_slug}' not found in {ecosystem_slug}")
                continue

            # Find to_agent (may be cross-ecosystem)
            to_agent_ecosystem_slug = delegation_config.get("to_agent_ecosystem_slug", ecosystem_slug)
            to_agent_ecosystem = db.query(Ecosystem).filter(
                Ecosystem.slug == to_agent_ecosystem_slug
            ).first()
            if not to_agent_ecosystem:
                logger.warning(f"To agent ecosystem '{to_agent_ecosystem_slug}' not found")
                continue

            to_agent = db.query(Agent).filter(
                Agent.slug == to_agent_slug,
                Agent.ecosystem_id == to_agent_ecosystem.id,
            ).first()
            if not to_agent:
                logger.warning(f"To agent '{to_agent_slug}' not found in {to_agent_ecosystem_slug}")
                continue

            # Check for existing delegation (avoid duplicates)
            existing = db.query(OrgDelegation).filter(
                OrgDelegation.ecosystem_id == ecosystem.id,
                OrgDelegation.from_agent_id == from_agent.id,
                OrgDelegation.to_agent_id == to_agent.id,
                OrgDelegation.task_description == delegation_config.get("task_description"),
            ).first()

            if existing:
                logger.debug(f"Delegation already exists: {from_agent_slug} -> {to_agent_slug}")
                continue

            delegation = OrgDelegation(
                ecosystem_id=ecosystem.id,
                from_agent_id=from_agent.id,
                to_agent_id=to_agent.id,
                target_role_slug=delegation_config.get("target_role_slug"),
                delegation_type=delegation_config.get("delegation_type", "task"),
                task_description=delegation_config.get("task_description"),
                task_context=delegation_config.get("task_context", {}),
                status=delegation_config.get("status", "pending"),
                urgency=delegation_config.get("urgency", "normal"),
            )
            db.add(delegation)
            db.commit()
            results["delegations_created"] += 1
            logger.info(f"Created delegation: {from_agent_slug} -> {to_agent_slug} ({delegation.status})")

        except Exception as e:
            logger.warning(f"Error seeding delegation: {e}")
            results["errors"].append(f"Delegation: {str(e)}")

    # Team-scoped role installs are intentionally no longer seeded here.
    # Runtime org resolution is ecosystem-scoped, so seeding team installs created
    # structure that did not materially affect public or workspace org behavior.
    results["team_role_installs_created"] = 0

    # ═══════════════════════════════════════════════════════════════
    # CACHE WARMING
    # ═══════════════════════════════════════════════════════════════

    try:
        from modules.services.org_structure_service import OrgStructureService, _org_cache

        # Invalidate all org caches after seeding
        _org_cache.invalidate_all()

        # Precompute routing tables for all ecosystems
        ecosystems = db.query(Ecosystem).filter(Ecosystem.is_active == True).all()
        for ecosystem in ecosystems:
            service = OrgStructureService(db, ecosystem_id=ecosystem.id)
            count = service.precompute_routing_table()
            if count > 0:
                logger.debug(f"Precomputed {count} routing rules for {ecosystem.slug}")

        results["routing_tables_warmed"] = len(ecosystems)
    except Exception as e:
        logger.warning(f"Failed to warm routing caches: {e}")
        results["routing_tables_warmed"] = 0

    # ═══════════════════════════════════════════════════════════════
    # SUMMARY
    # ═══════════════════════════════════════════════════════════════

    logger.info("=== ORG ROLES SEEDING COMPLETE ===")
    logger.info(f"  Roles created: {results['roles_created']}")
    logger.info(f"  Roles updated: {results['roles_updated']}")
    logger.info(f"  Roles skipped: {results['roles_skipped']}")
    logger.info(f"  Routing rules created: {results['routing_rules_created']}")
    logger.info(f"  Routing rules updated: {results['routing_rules_updated']}")
    logger.info(f"  Ecosystem routing rules: {results.get('ecosystem_routing_rules_created', 0)}")
    logger.info(f"  Assignments created: {results['assignments_created']}")
    logger.info(f"  Delegations created: {results.get('delegations_created', 0)}")
    logger.info(f"  Team role installs: {results.get('team_role_installs_created', 0)}")
    logger.info(f"  Frontend slots created: {results.get('frontend_slots_created', 0)}")
    logger.info(f"  Frontend slots updated: {results.get('frontend_slots_updated', 0)}")
    logger.info(f"  Routing tables warmed: {results.get('routing_tables_warmed', 0)}")
    if results["errors"]:
        logger.warning(f"  Errors: {len(results['errors'])}")

    return results


def _seed_role_assignment(
    db: Session,
    role: OrgRole,
    assignment_config: Dict[str, Any],
    results: Dict[str, Any],
) -> None:
    """
    Seed a single role assignment from config.

    Supports cross-ecosystem assignments where agent comes from a different ecosystem
    than the target ecosystem. Use `agent_ecosystem_slug` to specify the source ecosystem.

    Config format:
        ecosystem_slug: target-ecosystem      # Where the role is installed
        agent_slug: agent-name                # Agent to assign
        user_email: user@example.com          # User to assign (mutually exclusive with agent_slug)
        agent_ecosystem_slug: source-ecosystem  # Optional: agent's home ecosystem
        assignment_type: primary              # primary, backup, or delegate
    """
    ecosystem_slug = assignment_config.get("ecosystem_slug")
    agent_slug = assignment_config.get("agent_slug")
    user_email = assignment_config.get("user_email")
    assignment_type = assignment_config.get("assignment_type", "primary")
    # Cross-ecosystem support: agent can come from different ecosystem
    agent_ecosystem_slug = assignment_config.get("agent_ecosystem_slug", ecosystem_slug)

    if not ecosystem_slug:
        return

    has_agent = bool(agent_slug)
    has_user = bool(user_email)
    if has_agent == has_user:
        return

    # Applicability gate: if the role declares `applicable_to_ecosystems`
    # (stored under routing_config by `seed_org_roles`), skip assignments
    # whose target ecosystem isn't in that list. This is how POLYGONE
    # avoids ending up with installs for `social_host` / `reflective_contact`
    # etc. that don't fit its game-studio shape — the role still exists
    # platform-wide but doesn't get installed in (or coverage-checked for)
    # ecosystems where it's irrelevant.
    routing_config = role.routing_config or {}
    applicable_to = routing_config.get("applicable_to_ecosystems")
    if applicable_to is not None and ecosystem_slug not in applicable_to:
        logger.debug(
            "Skipping role assignment: '%s' is not applicable to ecosystem '%s' "
            "(applicable_to=%s)",
            role.slug, ecosystem_slug, applicable_to,
        )
        return

    # Find target ecosystem (where role is installed)
    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == ecosystem_slug).first()
    if not ecosystem:
        logger.warning(f"Ecosystem '{ecosystem_slug}' not found for role assignment")
        return

    agent = None
    user = None
    if has_agent:
        # Find agent's source ecosystem (may differ from target)
        agent_ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == agent_ecosystem_slug).first()
        if not agent_ecosystem:
            logger.warning(f"Agent ecosystem '{agent_ecosystem_slug}' not found")
            return

        # Find agent in its source ecosystem
        agent = db.query(Agent).filter(
            Agent.slug == agent_slug,
            Agent.ecosystem_id == agent_ecosystem.id,
        ).first()
        if not agent:
            logger.warning(f"Agent '{agent_slug}' not found in ecosystem '{agent_ecosystem_slug}'")
            return

        is_cross_ecosystem = agent_ecosystem.id != ecosystem.id
        if is_cross_ecosystem:
            logger.info(f"Cross-ecosystem assignment: {agent_slug} from {agent_ecosystem_slug} → {ecosystem_slug}")
    else:
        normalized_email = str(user_email or "").strip().lower()
        user = (
            db.query(User)
            .join(UserEcosystemMembership, UserEcosystemMembership.user_id == User.id)
            .filter(
                User.email.ilike(normalized_email),
                UserEcosystemMembership.ecosystem_id == ecosystem.id,
            )
            .first()
        )
        if not user:
            logger.warning(f"User '{user_email}' not found in ecosystem '{ecosystem_slug}'")
            return

    # Get or create role install
    install = db.query(OrgRoleInstall).filter(
        OrgRoleInstall.ecosystem_id == ecosystem.id,
        OrgRoleInstall.role_id == role.id,
    ).first()

    if not install:
        install = OrgRoleInstall(
            ecosystem_id=ecosystem.id,
            role_id=role.id,
            status="active",
            priority=0,
        )
        db.add(install)
        db.commit()
        db.refresh(install)

    # Check for existing assignment
    existing_query = db.query(OrgRoleAssignment).filter(
        OrgRoleAssignment.role_install_id == install.id,
    )
    if agent is not None:
        existing_query = existing_query.filter(OrgRoleAssignment.agent_id == agent.id)
    else:
        existing_query = existing_query.filter(OrgRoleAssignment.user_id == user.id)
    existing_assignment = existing_query.first()

    if existing_assignment:
        assignee_name = agent_slug or user_email
        logger.debug(f"Assignment already exists: {assignee_name} -> {role.slug}")
        return

    # Create assignment
    # Priority from config, or default based on assignment type
    priority = assignment_config.get("priority")
    if priority is None:
        priority = 0 if assignment_type == "primary" else -1

    assignment = OrgRoleAssignment(
        agent_id=agent.id if agent is not None else None,
        user_id=user.id if user is not None else None,
        role_install_id=install.id,
        ecosystem_id=ecosystem.id,
        assignment_type=assignment_type,
        priority=priority,
        is_active=True,
    )
    db.add(assignment)
    db.commit()
    results["assignments_created"] += 1
    assignee_name = agent_slug or user_email
    logger.info(f"Created assignment: {assignee_name} -> {role.slug} ({assignment_type})")


def unseed_org_roles(db: Session, system_only: bool = True) -> Dict[str, Any]:
    """
    Remove seeded organizational roles.

    Args:
        db: Database session
        system_only: If True, only removes system roles

    Returns:
        Dict with removal results
    """
    logger.info("=== REMOVING ORGANIZATIONAL ROLES ===")

    results = {
        "assignments_removed": 0,
        "installs_removed": 0,
        "rules_removed": 0,
        "roles_removed": 0,
    }

    # Remove assignments first (foreign key constraint)
    if system_only:
        system_role_ids = db.query(OrgRole.id).filter(OrgRole.is_system == True).all()
        system_role_ids = [r[0] for r in system_role_ids]

        installs = db.query(OrgRoleInstall).filter(
            OrgRoleInstall.role_id.in_(system_role_ids)
        ).all()
        install_ids = [i.id for i in installs]

        deleted = db.query(OrgRoleAssignment).filter(
            OrgRoleAssignment.role_install_id.in_(install_ids)
        ).delete(synchronize_session=False)
        results["assignments_removed"] = deleted

        deleted = db.query(OrgRoleInstall).filter(
            OrgRoleInstall.role_id.in_(system_role_ids)
        ).delete(synchronize_session=False)
        results["installs_removed"] = deleted

        deleted = db.query(OrgRoutingRule).filter(
            OrgRoutingRule.ecosystem_id == None
        ).delete(synchronize_session=False)
        results["rules_removed"] = deleted

        deleted = db.query(OrgRole).filter(
            OrgRole.is_system == True
        ).delete(synchronize_session=False)
        results["roles_removed"] = deleted
    else:
        db.query(OrgRoleAssignment).delete(synchronize_session=False)
        db.query(OrgRoleInstall).delete(synchronize_session=False)
        db.query(OrgRoutingRule).delete(synchronize_session=False)
        db.query(OrgRole).delete(synchronize_session=False)

    db.commit()

    logger.info(f"Removed {results['assignments_removed']} assignments")
    logger.info(f"Removed {results['installs_removed']} installs")
    logger.info(f"Removed {results['rules_removed']} routing rules")
    logger.info(f"Removed {results['roles_removed']} roles")

    return results


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    from modules.database import SessionLocal

    db = SessionLocal()
    try:
        result = seed_org_roles(db, force_update=True)
        print(f"Seeding result: {result}")
    finally:
        db.close()
