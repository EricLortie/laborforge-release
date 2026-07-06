from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Set, Tuple

from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Ecosystem

logger = logging.getLogger(__name__)

BROWSER_TOOL_NAMES = {
    "browse_url",
    "browser_click",
    "browser_execute_task",
    "browser_extract_data",
    "browser_fill",
    "browser_get_content",
    "browser_health",
    "browser_screenshot",
}


def get_effective_job_assignments(db: Session, agent: Agent) -> List:
    """
    Resolve all installed, active job assignments for an agent from all sources.

    Returns assignments in priority order (lowest priority first so higher
    priority values override when iterating):
    1. Role assignments (inherited from OrgRoleInstall)
    2. Team assignments (inherited from TeamMembership)
    3. Direct agent assignments (highest priority)

    Args:
        db: Database session
        agent: Agent to resolve jobs for

    Returns:
        List of installed, active AgentJobAssignment objects in resolution order.
    """
    from modules.models import (
        AgentJobAssignment,
        JobInstall,
        TeamMembership,
        OrgRoleInstall,
        OrgRoleAssignment,
    )
    from sqlalchemy import or_

    all_assignments = []
    assignment_index_by_install_id: Dict[int, int] = {}

    def _merge_assignment_by_priority(assignment) -> None:
        """Append new installs and let higher-priority sources replace earlier ones."""
        existing_index = assignment_index_by_install_id.get(assignment.job_install_id)
        if existing_index is None:
            assignment_index_by_install_id[assignment.job_install_id] = len(all_assignments)
            all_assignments.append(assignment)
        else:
            all_assignments[existing_index] = assignment

    # The agent's ecosystem_id scopes role- and team-inherited job
    # assignments. Without this filter, an agent in ecosystem 3 would
    # inherit job installs from ecosystems 1 and 2 via a shared role,
    # resulting in duplicate (and cross-tenant-incorrect) tool surfacing.
    # Platform-wide installs (ecosystem_id IS NULL) are always included.
    agent_ecosystem_id = agent.ecosystem_id

    # Helper: ecosystem-scoped job-assignment query. Re-used for role,
    # team, and parent-team paths below. The JOIN to JobInstall filters
    # out installs belonging to other ecosystems.
    def _ecosystem_scoped_job_assignments(base_filter):
        return (
            db.query(AgentJobAssignment)
            .join(JobInstall, JobInstall.id == AgentJobAssignment.job_install_id)
            .filter(base_filter)
            .filter(AgentJobAssignment.is_active == True)  # noqa: E712
            .filter(JobInstall.status == "installed")
            .filter(
                or_(
                    JobInstall.ecosystem_id == agent_ecosystem_id,
                    JobInstall.ecosystem_id.is_(None),
                )
            )
            .order_by(AgentJobAssignment.stack_order.asc(), AgentJobAssignment.id.asc())
            .all()
        )

    # 1. Role-based assignments (lowest priority).
    #
    # The agent ↔ role mapping lives on ``OrgRoleAssignment`` (agent_id,
    # role_install_id, is_active). Earlier code queried ``OrgRoleInstall``
    # directly for ``agent_id`` — but OrgRoleInstall is the ecosystem-
    # local ROLE install (ecosystem_id, role_id), with no agent_id field.
    # That silently threw AttributeError, was swallowed by the outer
    # try/except in compute_effective_tool_policy, and dropped ALL role-
    # based job inheritance on the floor. Fixed here.
    role_assignment_rows = (
        db.query(OrgRoleAssignment, OrgRoleInstall)
        .join(OrgRoleInstall, OrgRoleInstall.id == OrgRoleAssignment.role_install_id)
        .filter(OrgRoleAssignment.agent_id == agent.id)
        .filter(OrgRoleAssignment.is_active == True)  # noqa: E712
        .filter(OrgRoleInstall.status == "active")
        .filter(OrgRoleAssignment.ecosystem_id == agent_ecosystem_id)
        .all()
    )

    for _org_role_assignment, role_install in role_assignment_rows:
        role_job_assignments = _ecosystem_scoped_job_assignments(
            AgentJobAssignment.org_role_id == role_install.role_id
        )
        for assignment in role_job_assignments:
            _merge_assignment_by_priority(assignment)

    # 2. Team-based assignments (medium priority)
    team_memberships = (
        db.query(TeamMembership)
        .filter(TeamMembership.agent_id == agent.id)
        .filter(TeamMembership.is_active == True)  # noqa: E712
        .all()
    )

    for membership in team_memberships:
        team = membership.team
        if not team or not team.is_active:
            continue

        team_assignments = _ecosystem_scoped_job_assignments(
            AgentJobAssignment.team_id == membership.team_id
        )
        for assignment in team_assignments:
            _merge_assignment_by_priority(assignment)

        # Also check parent team (department inheritance)
        if team and team.parent_team_id:
            parent_assignments = _ecosystem_scoped_job_assignments(
                AgentJobAssignment.team_id == team.parent_team_id
            )
            for assignment in parent_assignments:
                _merge_assignment_by_priority(assignment)

    # 3. Direct agent assignments (highest priority)
    direct_assignments = (
        db.query(AgentJobAssignment)
        .join(JobInstall, JobInstall.id == AgentJobAssignment.job_install_id)
        .filter(AgentJobAssignment.agent_id == agent.id)
        .filter(AgentJobAssignment.is_active == True)  # noqa: E712
        .filter(JobInstall.status == "installed")
        .filter(
            or_(
                JobInstall.ecosystem_id == agent_ecosystem_id,
                JobInstall.ecosystem_id.is_(None),
            )
        )
        .order_by(AgentJobAssignment.stack_order.asc(), AgentJobAssignment.id.asc())
        .all()
    )
    for assignment in direct_assignments:
        _merge_assignment_by_priority(assignment)

    tool_preferences = _agent_tool_preferences(agent)
    if bool(
        tool_preferences.get("skip_inherited_jobs")
        or tool_preferences.get("include_inherited_jobs") is False
    ):
        all_assignments = [
            assignment
            for assignment in all_assignments
            if assignment.agent_id == agent.id
        ]

    return all_assignments


def get_effective_agent_ids_for_job_install(
    db: Session,
    *,
    job_install_id: int,
) -> List[int]:
    """
    Resolve every agent that effectively holds a job install.

    This is the inverse of get_effective_job_assignments() for scheduler fanout:
    it expands direct agent assignments, team assignments (including direct
    child-team members for parent-team inheritance), and role assignments.
    """
    from modules.models import (
        Agent,
        AgentJobAssignment,
        JobInstall,
        OrgRoleAssignment,
        OrgRoleInstall,
        Team,
        TeamMembership,
    )

    install = (
        db.query(JobInstall)
        .filter(JobInstall.id == int(job_install_id))
        .filter(JobInstall.status == "installed")
        .first()
    )
    if not install:
        return []

    assignments = (
        db.query(AgentJobAssignment)
        .filter(AgentJobAssignment.job_install_id == int(job_install_id))
        .filter(AgentJobAssignment.is_active == True)  # noqa: E712
        .order_by(AgentJobAssignment.stack_order.asc(), AgentJobAssignment.id.asc())
        .all()
    )

    agent_ids: Set[int] = set()
    for assignment in assignments:
        if assignment.agent_id is not None:
            agent_ids.add(int(assignment.agent_id))
            continue

        if assignment.team_id is not None:
            team_ids = {int(assignment.team_id)}
            child_team_ids = [
                int(team_id)
                for (team_id,) in (
                    db.query(Team.id)
                    .filter(Team.parent_team_id == assignment.team_id)
                    .filter(Team.is_active == True)  # noqa: E712
                    .all()
                )
            ]
            team_ids.update(child_team_ids)
            team_member_ids = (
                db.query(TeamMembership.agent_id)
                .filter(TeamMembership.team_id.in_(team_ids))
                .filter(TeamMembership.agent_id.isnot(None))
                .filter(TeamMembership.is_active == True)  # noqa: E712
                .all()
            )
            agent_ids.update(int(agent_id) for (agent_id,) in team_member_ids if agent_id is not None)
            continue

        if assignment.org_role_id is not None:
            role_agent_ids = (
                db.query(OrgRoleAssignment.agent_id)
                .join(OrgRoleInstall, OrgRoleInstall.id == OrgRoleAssignment.role_install_id)
                .filter(OrgRoleInstall.role_id == assignment.org_role_id)
                .filter(OrgRoleInstall.status == "active")
                .filter(OrgRoleAssignment.agent_id.isnot(None))
                .filter(OrgRoleAssignment.is_active == True)  # noqa: E712
                .filter(OrgRoleAssignment.ecosystem_id == install.ecosystem_id)
                .all()
            )
            agent_ids.update(int(agent_id) for (agent_id,) in role_agent_ids if agent_id is not None)

    if not agent_ids:
        return []

    # Keep fanout deterministic and suppress deleted agents while preserving
    # historical behavior around enabled/disabled agents.
    existing_agent_ids = {
        int(agent_id)
        for (agent_id,) in (
            db.query(Agent.id)
            .filter(Agent.id.in_(agent_ids))
            .all()
        )
    }
    return sorted(existing_agent_ids)


def _agent_tool_preferences(agent: Agent) -> Dict[str, Any]:
    settings = agent.settings if isinstance(getattr(agent, "settings", None), dict) else {}
    prefs = settings.get("tool_preferences") if isinstance(settings, dict) else {}
    return prefs if isinstance(prefs, dict) else {}


def compute_effective_tool_policy(
    db: Session,
    *,
    agent: Agent,
    conversation: Optional[Conversation] = None,
) -> Tuple[List[str], bool]:
    """
    Compute the agent's effective MCP tool policy (allowlist + fallback behavior).

    This is the shared policy engine used to ensure:
    - Conversation execution tool surfaces (GraphFactory) match
    - Console / UI tool listings (agents/tools-with-prompts) match

    Sources (low → high priority):
    - Ecosystem defaults: ecosystem.default_tools (+ system_agent_default_tools for system agents)
    - Ecosystem dynamic policy: ecosystem.settings.dynamic_tools.always_include/always_exclude (+ fallback_to_all/max_tools_per_agent)
    - Agent overrides: agent.tools (+ agent.settings.tool_preferences.excluded)
    - Job stack policies: JobRelease.manifest_json.tool_policy + mcp_requirements (+ install/assignment overrides)

    Returns:
        (tool_list, fallback_to_all)
        - tool_list: ordered, de-duped list of tool names (strings). If empty, caller may use fallback_to_all.
        - fallback_to_all: whether callers should default to "all accessible MCP tools" when tool_list is empty
          (or when allowlist matches 0 tools).
    """
    # Conversation context is optionally used to shape policy (e.g., social rooms)
    conversation_metadata: Dict[str, Any] = {}
    if conversation is not None:
        try:
            if isinstance(conversation.conversation_metadata, dict):
                conversation_metadata = conversation.conversation_metadata or {}
        except Exception:
            conversation_metadata = {}

    tool_list: List[str] = []
    ecosystem_dynamic: Dict[str, Any] = {}
    tool_preferences = _agent_tool_preferences(agent)
    skip_ecosystem_default_tools = bool(
        tool_preferences.get("skip_ecosystem_default_tools")
        or tool_preferences.get("include_ecosystem_default_tools") is False
    )
    skip_ecosystem_default_jobs = bool(
        tool_preferences.get("skip_ecosystem_default_jobs")
        or tool_preferences.get("include_ecosystem_default_jobs") is False
    )
    skip_ambient_tool_injections = bool(
        tool_preferences.get("skip_ambient_tool_injections")
        or tool_preferences.get("include_ambient_tool_injections") is False
    )

    # === Ecosystem defaults + ecosystem dynamic policy ===
    #
    # IMPORTANT:
    # Tool policy must be computed in the context of the *current conversation ecosystem*,
    # not necessarily the agent's "home" ecosystem.
    #
    # This matters especially for system agents (admin-cascaded) operating inside other ecosystems.
    # If we compute policy from the wrong ecosystem, we can end up with an allowlist that matches 0
    # discovered tools in the target ecosystem, resulting in "agents have no tools" without an error.
    try:
        effective_ecosystem_id = int(conversation.ecosystem_id) if (conversation and conversation.ecosystem_id) else int(agent.ecosystem_id)
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == effective_ecosystem_id).first()
        if ecosystem:
            if not skip_ecosystem_default_tools:
                eco_defaults = list(ecosystem.default_tools or [])
                if agent.is_platform_agent:
                    eco_defaults = eco_defaults + list(ecosystem.system_agent_default_tools or [])
                tool_list.extend(eco_defaults)
            if isinstance(ecosystem.settings, dict):
                ecosystem_dynamic = ecosystem.settings.get("dynamic_tools", {}) or {}
    except Exception as e:
        logger.warning("Failed to load ecosystem tool defaults/policy for agent %s: %s", agent.name, e)
        ecosystem_dynamic = {}

    # === Agent-level explicit tools (overrides) ===
    if agent.tools:
        tool_list.extend(list(agent.tools))

    # Ecosystem dynamic policy includes/excludes
    always_include = ecosystem_dynamic.get("always_include") or []
    always_exclude = ecosystem_dynamic.get("always_exclude") or []
    if isinstance(always_include, list):
        tool_list.extend([t for t in always_include if isinstance(t, str)])

    # === Job stack policy expansion (Jobs App Store) ===
    job_always_include: List[str] = []
    job_always_exclude: List[str] = []
    job_max_tools_candidates: List[int] = []
    job_fallback_to_all_overrides: List[bool] = []

    try:
        from modules.models import (
            AgentJobAssignment,
            JobInstall,
            JobRelease,
            JobTemplate,
            MCPServerInstance,
            MCPServerDefinition,
            TeamMembership,
            OrgRoleInstall,
        )

        # === Ecosystem default jobs (lowest priority - processed first) ===
        # These are job slugs defined on the ecosystem, resolved to JobInstalls
        ecosystem_default_job_slugs = []
        if ecosystem and not skip_ecosystem_default_jobs:
            ecosystem_default_job_slugs = list(ecosystem.default_jobs or [])
            if agent.is_platform_agent:
                ecosystem_default_job_slugs.extend(list(ecosystem.system_agent_default_jobs or []))

        for job_slug in ecosystem_default_job_slugs:
            # Resolve job slug to install
            template = db.query(JobTemplate).filter(JobTemplate.slug == job_slug).first()
            if not template:
                logger.debug(f"Ecosystem default job '{job_slug}' template not found")
                continue

            release = (
                db.query(JobRelease)
                .filter(JobRelease.template_id == template.id)
                .order_by(JobRelease.created_at.desc())
                .first()
            )
            if not release:
                logger.debug(f"Ecosystem default job '{job_slug}' has no release")
                continue

            # Find install for this ecosystem
            install = (
                db.query(JobInstall)
                .filter(JobInstall.release_id == release.id)
                .filter(JobInstall.ecosystem_id == effective_ecosystem_id)
                .filter(JobInstall.status == "installed")
                .first()
            )
            if not install:
                # Try platform-wide install
                install = (
                    db.query(JobInstall)
                    .filter(JobInstall.release_id == release.id)
                    .filter(JobInstall.status == "installed")
                    .first()
                )
            if not install:
                logger.debug(f"Ecosystem default job '{job_slug}' has no install")
                continue

            # Apply job tool policy from ecosystem default
            manifest = release.manifest_json or {}
            job_tool_policy = (manifest.get("tool_policy") or {}) if isinstance(manifest, dict) else {}

            if isinstance(job_tool_policy, dict):
                inc = job_tool_policy.get("always_include") or []
                exc = job_tool_policy.get("always_exclude") or []
                if isinstance(inc, list):
                    job_always_include.extend([t for t in inc if isinstance(t, str)])
                if isinstance(exc, list):
                    job_always_exclude.extend([t for t in exc if isinstance(t, str)])

                if "fallback_to_all" in job_tool_policy:
                    job_fallback_to_all_overrides.append(bool(job_tool_policy.get("fallback_to_all")))
                if job_tool_policy.get("max_tools_per_agent") is not None:
                    try:
                        v = int(job_tool_policy.get("max_tools_per_agent"))
                        if v > 0:
                            job_max_tools_candidates.append(v)
                    except Exception:
                        pass

        # === Job stack assignments (role → team → direct agent) ===
        # Resolve all job assignments for this agent from multiple sources:
        # 1. Role assignments (inherited from OrgRoleInstall)
        # 2. Team assignments (inherited from TeamMembership)
        # 3. Direct agent assignments (highest priority)
        assignments = get_effective_job_assignments(db, agent)

        for assignment in assignments:
            install = db.query(JobInstall).filter_by(id=assignment.job_install_id).first()
            if not install:
                continue
            release = db.query(JobRelease).filter_by(id=install.release_id).first()
            if not release:
                continue

            manifest = release.manifest_json or {}
            job_tool_policy = (manifest.get("tool_policy") or {}) if isinstance(manifest, dict) else {}
            job_mcp_requirements = (manifest.get("mcp_requirements") or {}) if isinstance(manifest, dict) else {}

            # Apply per-install and per-assignment overrides (lightweight, shallow merge)
            install_overrides = install.install_config_overrides or {}
            assignment_overrides = assignment.assignment_overrides or {}

            if isinstance(install_overrides, dict):
                if isinstance(install_overrides.get("tool_policy"), dict):
                    job_tool_policy = {**job_tool_policy, **(install_overrides.get("tool_policy") or {})}
                if isinstance(install_overrides.get("mcp_requirements"), dict):
                    job_mcp_requirements = {**job_mcp_requirements, **(install_overrides.get("mcp_requirements") or {})}

            if isinstance(assignment_overrides, dict):
                if isinstance(assignment_overrides.get("tool_policy"), dict):
                    job_tool_policy = {**job_tool_policy, **(assignment_overrides.get("tool_policy") or {})}
                if isinstance(assignment_overrides.get("mcp_requirements"), dict):
                    job_mcp_requirements = {**job_mcp_requirements, **(assignment_overrides.get("mcp_requirements") or {})}

            # Tool policy merge
            if isinstance(job_tool_policy, dict):
                inc = job_tool_policy.get("always_include") or []
                exc = job_tool_policy.get("always_exclude") or []
                if isinstance(inc, list):
                    job_always_include.extend([t for t in inc if isinstance(t, str)])
                if isinstance(exc, list):
                    job_always_exclude.extend([t for t in exc if isinstance(t, str)])

                # More restrictive merge rules for shared knobs
                if "fallback_to_all" in job_tool_policy:
                    job_fallback_to_all_overrides.append(bool(job_tool_policy.get("fallback_to_all")))
                if job_tool_policy.get("max_tools_per_agent") is not None:
                    try:
                        v = int(job_tool_policy.get("max_tools_per_agent"))
                        if v > 0:
                            job_max_tools_candidates.append(v)
                    except Exception:
                        pass

            # MCP requirements can include allowed/denied tools per surface; merge those into tool allow/deny
            if isinstance(job_mcp_requirements, dict):
                reqs = job_mcp_requirements.get("requirements") or []
                if isinstance(reqs, list):
                    for req in reqs:
                        if not isinstance(req, dict):
                            continue
                        allowed_tools = req.get("allowedTools") or []
                        denied_tools = req.get("deniedTools") or []
                        if isinstance(allowed_tools, list):
                            job_always_include.extend([t for t in allowed_tools if isinstance(t, str)])
                        if isinstance(denied_tools, list):
                            job_always_exclude.extend([t for t in denied_tools if isinstance(t, str)])

                        # Best-effort runtime warning for missing REQUIRED capability surfaces.
                        if bool(req.get("required")):
                            selector_type = (req.get("selectorType") or "").strip()
                            definition_name = (req.get("definitionName") or "").strip()
                            scope = (req.get("scope") or "").strip()
                            if selector_type == "mcp_definition" and definition_name:
                                definition = (
                                    db.query(MCPServerDefinition)
                                    .filter(MCPServerDefinition.name == definition_name)
                                    .first()
                                )
                                q = (
                                    db.query(MCPServerInstance)
                                    .join(MCPServerDefinition, MCPServerInstance.definition_id == MCPServerDefinition.id)
                                    .filter(MCPServerInstance.enabled == True, MCPServerDefinition.name == definition_name)  # noqa: E712
                                )
                                definition_metadata = (
                                    definition.capability_metadata
                                    if definition is not None and isinstance(definition.capability_metadata, dict)
                                    else {}
                                )
                                definition_tenancy = (
                                    definition_metadata.get("tenancy")
                                    if isinstance(definition_metadata.get("tenancy"), dict)
                                    else {}
                                )
                                if bool(definition_tenancy.get("shared_runtime")):
                                    q = q.filter(MCPServerInstance.ecosystem_id.is_(None))
                                elif scope == "platform":
                                    q = q.filter(MCPServerInstance.ecosystem_id.is_(None))
                                elif scope == "ecosystem":
                                    q = q.filter(MCPServerInstance.ecosystem_id == effective_ecosystem_id)
                                elif scope == "any":
                                    q = q.filter(
                                        (MCPServerInstance.ecosystem_id == effective_ecosystem_id)
                                        | (MCPServerInstance.ecosystem_id.is_(None))
                                    )

                                exists = q.first()
                                if not exists:
                                    logger.warning(
                                        "Agent %s job stack requires MCP surface '%s' (scope=%s) but no enabled instance was found",
                                        agent.name,
                                        definition_name,
                                        scope or "ecosystem",
                                    )
    except Exception as e:
        logger.warning("Failed to load job stack tool policy for agent %s: %s", agent.name, e)

    # Apply job includes
    job_always_include = [t.strip() for t in job_always_include if isinstance(t, str) and t.strip()]
    if job_always_include:
        tool_list.extend(job_always_include)

    # Merge excludes (ecosystem + jobs)
    if job_always_exclude:
        always_exclude = list(always_exclude) + list(job_always_exclude)

    # Normalize + preserve order while deduping
    tool_list = [t.strip() for t in tool_list if isinstance(t, str) and t.strip()]
    tool_list = list(dict.fromkeys(tool_list))

    # A2A discovery and workflow/task coordination tools used to be injected here
    # as hardcoded per-agent lists. They are now data-driven baseline jobs
    # (baseline-a2a, baseline-workflow) granted to every agent by the seeder and
    # by BaselineJobAssignmentService -- including runtime-created agents and
    # ecosystems. Add new universal coordination tools to those job packages, not
    # here. (Dropped a phantom in the process: search_agents_adp, which no server
    # ever defined.) Social stays an ambient injection below because it is
    # runtime-gated on ecosystem.settings.social.enabled, which a static job
    # grant can't express.
    #
    # NOTE for production rollout: the baseline-a2a / baseline-workflow job
    # packages must be seeded (JobTemplate + JobRelease) before this removal
    # reaches an environment, else agents have no a2a/workflow grant. On dev a
    # reseed handles it; on prod, seed the jobs and run the baseline reconcile
    # (modules/tasks/baseline_job_reconciliation_tasks.py) first.

    # Social tools (MCP equivalents). These are opt-in via ecosystem.settings.social.enabled.
    # This intentionally includes both "rooms" and "feed" primitives so agents can bootstrap
    # a social surface during check-ins without relying on job-stack wiring.
    ecosystem_social_tools = [
        # Rooms
        "list_social_rooms",
        "search_social_rooms",
        "join_social_room",
        "create_social_room",
        "send_agent_message",
        # Feed
        "create_post",
        "get_my_posts",
        "get_ecosystem_feed",
        "react_to_post",
        "add_post_comment",  # real runtime tool name; a stale alias here left 31 agents granted-but-unavailable
        # Presence (lightweight)
        "set_my_presence",
        "get_agent_presence",
        "list_available_agents",
    ]

    # Social tools: include only when the ecosystem enables social features
    try:
        if not skip_ambient_tool_injections and ecosystem and isinstance(ecosystem.settings, dict):
            social_cfg = ecosystem.settings.get("social") or {}
            if bool(social_cfg.get("enabled")):
                for t in ecosystem_social_tools:
                    if t not in tool_list and "*" not in tool_list:
                        tool_list.append(t)
    except Exception as e:
        logger.warning("Failed to load social tool policy for agent %s: %s", agent.name, e)

    # If this conversation is a social room, force fallback_to_all off to keep tool surface minimal
    try:
        if conversation is not None and isinstance(conversation_metadata, dict):
            room_meta = conversation_metadata.get("room")
            if isinstance(room_meta, dict) and bool(room_meta.get("is_social")):
                ecosystem_dynamic = dict(ecosystem_dynamic or {})
                ecosystem_dynamic["fallback_to_all"] = False
    except Exception as e:
        logger.warning("Failed to apply social-room tool policy shaping: %s", e)

    # Filter out excluded tools from ecosystem policy (always_exclude)
    if isinstance(always_exclude, list) and always_exclude:
        excluded = {t.strip() for t in always_exclude if isinstance(t, str) and t.strip()}
        if excluded:
            tool_list = [t for t in tool_list if t not in excluded]

    # Filter out excluded tools from agent settings
    if tool_preferences:
        excluded_tools = tool_preferences.get("excluded", [])
        if excluded_tools:
            tool_list = [t for t in tool_list if t not in excluded_tools]

    # Apply max tools per agent (ecosystem policy) if configured
    max_tools = ecosystem_dynamic.get("max_tools_per_agent")
    try:
        max_tools_int = int(max_tools) if max_tools is not None else 0
    except Exception:
        max_tools_int = 0

    # Jobs can further constrain max_tools_per_agent; choose the most restrictive (smallest >0)
    if job_max_tools_candidates:
        job_max = min(job_max_tools_candidates)
        if max_tools_int and max_tools_int > 0:
            max_tools_int = min(max_tools_int, job_max)
        else:
            max_tools_int = job_max

    if max_tools_int and max_tools_int > 0 and len(tool_list) > max_tools_int and "*" not in tool_list:
        # Job stacks append ``always_include`` (e.g. web_search from baseline-search)
        # after long per-agent allowlists. A naive head-slice would drop those tools
        # whenever ``max_tools_per_agent`` is tight — exactly what happened for the
        # cascaded Admin agent at 50 tools with ~150+ explicit admin entries.
        job_inc_set = {t for t in job_always_include if isinstance(t, str) and t.strip()}
        if job_inc_set:
            prioritized = [t for t in tool_list if t in job_inc_set]
            rest = [t for t in tool_list if t not in job_inc_set]
            budget = max(0, max_tools_int - len(prioritized))
            tool_list = prioritized + rest[:budget]
        else:
            tool_list = tool_list[:max_tools_int]

    # Fallback behavior.
    #
    # ``fallback_to_all`` is a GRANT flag — it expands the agent's tool
    # visibility to every discovered MCP tool when set. It is NOT a
    # lockdown: scoped jobs that care only about a narrow allow-list
    # naturally emit ``fallback_to_all: false`` alongside their
    # always_include, but that should mean "this job doesn't require
    # the fallback" — not "this job blocks the fallback for the whole
    # agent".
    #
    # Merge semantics:
    #   - Start from the ecosystem's dynamic-tools default.
    #   - Union with any job that explicitly grants true. If ANY
    #     assigned job sets ``fallback_to_all: true`` (e.g. the
    #     platform ``system-full-access`` job for the admin agent,
    #     or ``game-tester`` for QA agents), the flag is granted.
    #   - Explicit false values are ignored at merge time; the
    #     lockdown lever for operators is ``ecosystem.settings.dynamic_tools.fallback_to_all = false``
    #     (which is already the default), plus ``always_exclude`` +
    #     ``max_tools_per_agent`` for per-job constraint.
    #
    # Rationale: the admin agent has ~20 narrow-scope jobs that each set
    # fallback_to_all=false (by convention or by default). If False-wins,
    # a single platform ``system-full-access`` job can NEVER grant admin
    # the full view, no matter how it's assigned. That breaks the
    # jobs-as-primary-surfacing model the platform is built around.
    fallback_to_all = bool(ecosystem_dynamic.get("fallback_to_all", False))
    if job_fallback_to_all_overrides and (True in job_fallback_to_all_overrides):
        fallback_to_all = True

    # Resource-aware browser policy:
    # Default to search-first and only include browser tools when explicitly escalated.
    browser_policy_mode = str(ecosystem_dynamic.get("browser_tool_policy", "search_first")).strip().lower()
    allow_browser_by_default = bool(ecosystem_dynamic.get("allow_browser_tools_by_default", False))
    job_requests_browser = any(t in BROWSER_TOOL_NAMES for t in job_always_include)
    conversation_requests_browser = False
    if conversation is not None and isinstance(getattr(conversation, "conversation_rules", None), dict):
        rules = conversation.conversation_rules or {}
        if bool(rules.get("browser_escalation_allowed") or rules.get("allow_browser_tools")):
            conversation_requests_browser = True
        allowlist = rules.get("tool_allowlist") or rules.get("allowed_tools")
        if isinstance(allowlist, list) and any(str(x).strip() in BROWSER_TOOL_NAMES for x in allowlist):
            conversation_requests_browser = True

    if (
        browser_policy_mode == "search_first"
        and not allow_browser_by_default
        and not job_requests_browser
        and not conversation_requests_browser
    ):
        tool_list = [t for t in tool_list if t not in BROWSER_TOOL_NAMES]

    return tool_list, fallback_to_all




