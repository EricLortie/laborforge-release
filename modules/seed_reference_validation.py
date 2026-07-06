"""
Seed reference validation helpers for launch-quality seeding.

These checks validate cross-file references that schema validation alone cannot catch:
- ecosystem/user/team/agent/org-role references inside imported YAML data
- org_roles.yaml references to ecosystems, agents, users, teams, and role slugs
"""

from __future__ import annotations

from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set

from modules.org_seed_config import load_org_roles_config
from modules.membership_roles_config import load_system_membership_roles
from modules.schema_definitions import ValidationResult
from modules.seed_membership_roles import SYSTEM_ROLES


def _normalize_slug(value: Any) -> str:
    return str(value or "").strip()


def _normalize_email(value: Any) -> str:
    return str(value or "").strip().lower()


def _collect_membership_role_slugs(ecosystems: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
    """Build a map of ``{ecosystem_slug -> {role_slug -> access_tier}}``.

    System roles are pulled from
    ``imports/packages/platform/system/membership_roles.yaml`` when available,
    falling back to the hardcoded ``SYSTEM_ROLES`` constant in
    ``modules/seed_membership_roles`` to stay consistent with the seeder's
    fallback path.  Ecosystem-specific roles declared in each ecosystem.yaml
    are layered on top so per-tenant overrides participate in validation.
    """
    yaml_system_roles = load_system_membership_roles()
    source_system_roles = yaml_system_roles if yaml_system_roles is not None else SYSTEM_ROLES

    system_roles = {
        _normalize_slug(role.get("slug")): _normalize_slug(role.get("access_tier") or "member")
        for role in source_system_roles
        if _normalize_slug(role.get("slug"))
    }

    by_ecosystem: Dict[str, Dict[str, str]] = {}
    for ecosystem in ecosystems:
        ecosystem_slug = _normalize_slug(ecosystem.get("slug"))
        roles = dict(system_roles)
        for role in ecosystem.get("membership_roles", []) or []:
            role_slug = _normalize_slug(role.get("slug"))
            if role_slug:
                roles[role_slug] = _normalize_slug(role.get("access_tier") or "member")
        by_ecosystem[ecosystem_slug] = roles
    return by_ecosystem


def _collect_teams_by_ecosystem(ecosystems: Iterable[Dict[str, Any]]) -> Dict[str, Set[str]]:
    teams_by_ecosystem: Dict[str, Set[str]] = defaultdict(set)
    for ecosystem in ecosystems:
        ecosystem_slug = _normalize_slug(ecosystem.get("slug"))
        for team in ecosystem.get("teams", []) or []:
            team_slug = _normalize_slug(team.get("slug"))
            if team_slug:
                teams_by_ecosystem[ecosystem_slug].add(team_slug)
    return teams_by_ecosystem


def _collect_agents_by_ecosystem(agents: Iterable[Dict[str, Any]]) -> Dict[str, Set[str]]:
    agents_by_ecosystem: Dict[str, Set[str]] = defaultdict(set)
    for agent in agents:
        ecosystem_slug = _normalize_slug(agent.get("ecosystem_name"))
        agent_slug = _normalize_slug(agent.get("slug"))
        if ecosystem_slug and agent_slug:
            agents_by_ecosystem[ecosystem_slug].add(agent_slug)
    return agents_by_ecosystem


def _collect_users_by_ecosystem(users: Iterable[Dict[str, Any]]) -> Dict[str, Set[str]]:
    users_by_ecosystem: Dict[str, Set[str]] = defaultdict(set)
    for user in users:
        ecosystem_slug = _normalize_slug(user.get("ecosystem_name"))
        email = _normalize_email(user.get("email"))
        if ecosystem_slug and email:
            users_by_ecosystem[ecosystem_slug].add(email)
    return users_by_ecosystem


def _collect_user_emails(users: Iterable[Dict[str, Any]]) -> Set[str]:
    return {
        email
        for email in (_normalize_email(user.get("email")) for user in users)
        if email
    }


def _collect_org_role_slugs(org_roles_config: Optional[Dict[str, Any]]) -> Set[str]:
    if not org_roles_config:
        return set()
    return {
        _normalize_slug(role.get("slug"))
        for role in org_roles_config.get("roles", []) or []
        if _normalize_slug(role.get("slug"))
    }


def validate_import_seed_references(
    config_dir: Path,
    imported_data: Dict[str, List[Dict[str, Any]]],
) -> ValidationResult:
    """
    Validate cross-file references in imported ecosystem/user YAML data.
    """
    errors: List[str] = []
    warnings: List[str] = []

    ecosystems = imported_data.get("ecosystems", [])
    agents = imported_data.get("agents", [])
    users = imported_data.get("users", [])

    ecosystem_slugs = {
        _normalize_slug(ecosystem.get("slug"))
        for ecosystem in ecosystems
        if _normalize_slug(ecosystem.get("slug"))
    }
    agents_by_ecosystem = _collect_agents_by_ecosystem(agents)
    users_by_ecosystem = _collect_users_by_ecosystem(users)
    teams_by_ecosystem = _collect_teams_by_ecosystem(ecosystems)
    membership_roles_by_ecosystem = _collect_membership_role_slugs(ecosystems)
    org_role_slugs = _collect_org_role_slugs(load_org_roles_config())

    for ecosystem in ecosystems:
        ecosystem_slug = _normalize_slug(ecosystem.get("slug"))
        for team in ecosystem.get("teams", []) or []:
            team_slug = _normalize_slug(team.get("slug"))
            for member in team.get("members", []) or []:
                member_agent_slug = _normalize_slug(member.get("agent_slug"))
                member_user_email = _normalize_email(member.get("user_email"))
                if bool(member_agent_slug) == bool(member_user_email):
                    errors.append(
                        f"Team '{ecosystem_slug}/{team_slug}' members must set exactly one of "
                        f"'agent_slug' or 'user_email'"
                    )
                    continue
                if member_agent_slug and member_agent_slug not in agents_by_ecosystem.get(ecosystem_slug, set()):
                    errors.append(
                        f"Team '{ecosystem_slug}/{team_slug}' references unknown agent "
                        f"'{member_agent_slug}'"
                    )
                if member_user_email and member_user_email not in users_by_ecosystem.get(ecosystem_slug, set()):
                    errors.append(
                        f"Team '{ecosystem_slug}/{team_slug}' references unknown user membership "
                        f"'{member_user_email}'"
                    )

    for user in users:
        email = _normalize_email(user.get("email"))
        ecosystem_slug = _normalize_slug(user.get("ecosystem_name"))
        if ecosystem_slug not in ecosystem_slugs:
            errors.append(
                f"User '{email}' references unknown ecosystem '{ecosystem_slug}'"
            )
            continue

        membership_role_slug = _normalize_slug(user.get("membership_role_slug"))
        if membership_role_slug:
            role_map = membership_roles_by_ecosystem.get(ecosystem_slug, {})
            if membership_role_slug not in role_map:
                errors.append(
                    f"User '{email}' in ecosystem '{ecosystem_slug}' references unknown "
                    f"membership role '{membership_role_slug}'"
                )
            else:
                access_tier = role_map[membership_role_slug]
                legacy_role = _normalize_slug(user.get("role") or "member")
                if legacy_role and legacy_role != access_tier:
                    errors.append(
                        f"User '{email}' in ecosystem '{ecosystem_slug}' has legacy role "
                        f"'{legacy_role}' but membership_role_slug '{membership_role_slug}' maps "
                        f"to access tier '{access_tier}'"
                    )

        for assignment in user.get("org_role_assignments", []) or []:
            role_slug = _normalize_slug(assignment.get("role_slug"))
            if role_slug not in org_role_slugs:
                errors.append(
                    f"User '{email}' in ecosystem '{ecosystem_slug}' references unknown org role "
                    f"'{role_slug}'"
                )

        for membership in user.get("team_memberships", []) or []:
            team_slug = _normalize_slug(membership.get("team_slug"))
            if team_slug not in teams_by_ecosystem.get(ecosystem_slug, set()):
                errors.append(
                    f"User '{email}' in ecosystem '{ecosystem_slug}' references unknown team "
                    f"'{team_slug}'"
                )

    return ValidationResult(
        is_valid=not errors,
        errors=errors,
        warnings=warnings,
        info=[],
    )


def validate_org_role_seed_references(
    config: Dict[str, Any],
    *,
    ecosystem_slugs: Iterable[str],
    agents_by_ecosystem: Dict[str, Set[str]],
    users_by_ecosystem: Dict[str, Set[str]],
    teams_by_ecosystem: Dict[str, Set[str]],
) -> ValidationResult:
    """
    Validate org_roles.yaml references against known ecosystems, agents, users, and teams.
    """
    errors: List[str] = []
    ecosystem_slug_set = {_normalize_slug(slug) for slug in ecosystem_slugs if _normalize_slug(slug)}
    role_slugs = _collect_org_role_slugs(config)

    def require_ecosystem(ecosystem_slug: Any, context: str) -> str:
        normalized = _normalize_slug(ecosystem_slug)
        if normalized not in ecosystem_slug_set:
            errors.append(f"{context} references unknown ecosystem '{normalized}'")
        return normalized

    def require_role(role_slug: Any, context: str) -> str:
        normalized = _normalize_slug(role_slug)
        if normalized not in role_slugs:
            errors.append(f"{context} references unknown org role '{normalized}'")
        return normalized

    def require_agent(ecosystem_slug: str, agent_slug: Any, context: str) -> str:
        normalized = _normalize_slug(agent_slug)
        if normalized not in agents_by_ecosystem.get(ecosystem_slug, set()):
            errors.append(
                f"{context} references unknown agent '{normalized}' in ecosystem "
                f"'{ecosystem_slug}'"
            )
        return normalized

    def require_user(ecosystem_slug: str, user_email: Any, context: str) -> str:
        normalized = _normalize_email(user_email)
        if normalized not in users_by_ecosystem.get(ecosystem_slug, set()):
            errors.append(
                f"{context} references unknown user '{normalized}' in ecosystem "
                f"'{ecosystem_slug}'"
            )
        return normalized

    for role in config.get("roles", []) or []:
        role_slug = _normalize_slug(role.get("slug"))
        require_role(role_slug, f"role '{role_slug}'")
        for authority_list_name in ("can_escalate_to", "can_delegate_to"):
            for referenced_role in ((role.get("authority_config") or {}).get(authority_list_name) or []):
                if _normalize_slug(referenced_role) not in {"human"}:
                    require_role(
                        referenced_role,
                        f"role '{role_slug}' authority_config.{authority_list_name}",
                    )
        routing_config = role.get("routing_config") or {}
        if routing_config.get("fallback_role"):
            require_role(
                routing_config.get("fallback_role"),
                f"role '{role_slug}' routing_config.fallback_role",
            )
        if routing_config.get("escalation_role"):
            escalation_role = _normalize_slug(routing_config.get("escalation_role"))
            if escalation_role not in {"human"}:
                require_role(
                    escalation_role,
                    f"role '{role_slug}' routing_config.escalation_role",
                )
        for assignment in role.get("seed_assignments", []) or []:
            target_ecosystem_slug = require_ecosystem(
                assignment.get("ecosystem_slug"),
                f"role '{role_slug}' seed assignment",
            )
            has_agent = bool(_normalize_slug(assignment.get("agent_slug")))
            has_user = bool(_normalize_email(assignment.get("user_email")))
            if has_agent == has_user:
                errors.append(
                    f"role '{role_slug}' seed assignment for ecosystem '{target_ecosystem_slug}' "
                    "must set exactly one of 'agent_slug' or 'user_email'"
                )
                continue
            if has_agent:
                agent_ecosystem_slug = require_ecosystem(
                    assignment.get("agent_ecosystem_slug") or target_ecosystem_slug,
                    f"role '{role_slug}' seed assignment agent ecosystem",
                )
                require_agent(
                    agent_ecosystem_slug,
                    assignment.get("agent_slug"),
                    f"role '{role_slug}' seed assignment",
                )
            if has_user:
                require_user(
                    target_ecosystem_slug,
                    assignment.get("user_email"),
                    f"role '{role_slug}' seed assignment",
                )

    for rule in config.get("routing_rules", []) or []:
        rule_slug = _normalize_slug(rule.get("slug"))
        require_role(rule.get("target_role_slug"), f"routing rule '{rule_slug}' target")
        fallback_role = _normalize_slug(rule.get("fallback_role_slug"))
        if fallback_role:
            require_role(fallback_role, f"routing rule '{rule_slug}' fallback")

    for rule in config.get("ecosystem_routing_rules", []) or []:
        rule_slug = _normalize_slug(rule.get("slug"))
        require_ecosystem(rule.get("ecosystem_slug"), f"ecosystem routing rule '{rule_slug}'")
        require_role(rule.get("target_role_slug"), f"ecosystem routing rule '{rule_slug}' target")
        fallback_role = _normalize_slug(rule.get("fallback_role_slug"))
        if fallback_role:
            require_role(fallback_role, f"ecosystem routing rule '{rule_slug}' fallback")

    for delegation in config.get("seed_delegations", []) or []:
        ecosystem_slug = require_ecosystem(
            delegation.get("ecosystem_slug"),
            "seed delegation",
        )
        require_agent(
            ecosystem_slug,
            delegation.get("from_agent_slug"),
            "seed delegation from_agent",
        )
        to_agent_ecosystem_slug = require_ecosystem(
            delegation.get("to_agent_ecosystem_slug") or ecosystem_slug,
            "seed delegation to_agent ecosystem",
        )
        require_agent(
            to_agent_ecosystem_slug,
            delegation.get("to_agent_slug"),
            "seed delegation to_agent",
        )
        target_role_slug = _normalize_slug(delegation.get("target_role_slug"))
        if target_role_slug:
            require_role(target_role_slug, "seed delegation target_role")

    for slot in config.get("seed_frontend_slots", []) or []:
        slot_name = _normalize_slug(slot.get("slot_name"))
        require_ecosystem(slot.get("ecosystem_slug"), f"frontend slot '{slot_name}'")
        role_slug = _normalize_slug(slot.get("role_slug"))
        if role_slug:
            require_role(role_slug, f"frontend slot '{slot_name}' role")

    return ValidationResult(
        is_valid=not errors,
        errors=errors,
        warnings=[],
        info=[],
    )
